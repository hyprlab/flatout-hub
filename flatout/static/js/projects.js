/* The Projects page: the list (drag to reorder, show, feature, edit, sync,
 * remove with undo), adding a project, and the GitHub and sync settings.
 * Also the Overview's Sync now button. Everything goes through the JSON
 * API (api_projects.py), the same endpoints a token or an agent uses.
 */
(function () {
  "use strict";

  var F = window.Flatout;
  if (!F) return;

  function el(tag, attrs, children) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else if (k.slice(0, 2) === "on") node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v === true ? "" : v);
    });
    (children || []).forEach(function (c) {
      if (c === null || c === undefined || c === false) return;
      node.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    });
    return node;
  }
  function call(method, url, body) {
    var opts = { method: method, headers: { "X-CSRF": F.csrf, "Accept": "application/json" } };
    if (body instanceof FormData) {
      opts.body = body;
    } else if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    return fetch(url, opts).then(function (resp) {
      return resp.json().catch(function () { return {}; }).then(function (data) {
        if (!resp.ok) {
          var e = new Error((data.errors && data.errors[0] ? data.errors[0].message : data.error) || "Something went wrong.");
          e.data = data;
          throw e;
        }
        return data;
      });
    }, function () { throw new Error("Can't reach the server."); });
  }
  function ago(iso) {
    if (!iso) return "never";
    var s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 60) return "just now";
    if (s < 3600) return Math.round(s / 60) + " min ago";
    if (s < 86400) return Math.round(s / 3600) + " h ago";
    return new Date(iso).toLocaleDateString();
  }
  function showError(id, err) {
    var box = document.getElementById(id);
    if (!box) return;
    box.textContent = err ? err.message : "";
    box.hidden = !err;
  }

  /* ————— Sync now (the Overview and this page) ————— */
  var page = document.getElementById("projects-page");
  var state = { projects: [], editing: null, syncingAll: false, following: {} };
  var syncButtons = [].slice.call(document.querySelectorAll("[data-sync-all]"));

  // Asks for a job until it ends, then hands it over (null if asking failed).
  function followJob(job, done) {
    call("GET", "/api/v1/jobs/" + job.id).then(function (data) {
      if (data.job.status === "queued" || data.job.status === "running") {
        setTimeout(function () { followJob(job, done); }, 1200);
      } else {
        done(data.job);
      }
    }, function (err) { F.toastError(err); done(null); });
  }
  // A sync of everything, started here or elsewhere (the schedule, a
  // webhook): the Sync now buttons and every row show it running.
  function followSyncAll(job, mine) {
    if (state.following[job.id]) return;
    state.following[job.id] = true;
    state.syncingAll = true;
    syncButtons.forEach(function (b) { F.setBusy(b, true); });
    syncState(true);
    if (page) render();
    followJob(job, function (done) {
      delete state.following[job.id];
      state.syncingAll = false;
      syncButtons.forEach(function (b) { F.setBusy(b, false); });
      syncState(false);
      if (done && done.status === "failed") {
        F.toast("The sync failed: " + done.log.split("\n").slice(-2, -1)[0], null, null, true);
      }
      if (page) loadProjects();
      else if (done && done.status !== "failed" && mine) F.reloadWith("Synced.");
    });
  }
  function syncState(on) {
    var box = document.getElementById("sync-state");
    if (!box) return;
    box.textContent = "";
    if (on) box.append(el("span", { class: "spinner", "aria-hidden": "true" }), "Syncing every project and looking for new ones…");
    box.classList.toggle("is-syncing", on);
  }
  syncButtons.forEach(function (btn) {
    btn.addEventListener("click", function () {
      F.setBusy(btn, true);
      call("POST", "/api/v1/sync").then(function (data) { followSyncAll(data.job, true); },
                                         function (err) { F.setBusy(btn, false); F.toastError(err); });
    });
    if (btn.dataset.job) followSyncAll({ id: btn.dataset.job }, false);
  });

  if (!page) return;

  /* ————— The list ————— */
  var rows = document.getElementById("project-rows");

  function iconOf(p) {
    if (p.icon) return el("img", { class: "prow__icon" + (p.icon_round ? " p-round" : ""), src: p.icon, alt: "", width: 44, height: 44, loading: "lazy" });
    var letter = el("span", { class: "prow__icon prow__icon--letter", text: (p.name || "?").charAt(0).toUpperCase() });
    letter.style.background = p.color;
    return letter;
  }
  function sources(p) {
    var out = [];
    if (p.github_repo) out.push(el("a", { class: "chip chip--muted", href: p.source_url, target: "_blank", rel: "noopener", text: p.github_repo }));
    if (p.site_url) {
      out.push(el("a", { class: "chip" + (p.site_kind === "flatout" ? " chip--flatout" : " chip--muted"), href: p.site_url,
                         target: "_blank", rel: "noopener", title: p.site_kind === "flatout" ? "A Flatout site" : "A website",
                         text: p.site_url.replace(/^https?:\/\//, "") }));
    }
    return out;
  }
  function toggle(p, key, label) {
    var input = el("input", { type: "checkbox", class: "switch", "aria-label": label + ": " + p.name });
    input.checked = !!p[key];
    input.addEventListener("change", function () {
      var body = {};
      body[key] = input.checked;
      call("PATCH", "/api/v1/projects/" + p.id, body).then(function (data) {
        Object.assign(p, data.project);
      }, function (err) { input.checked = !input.checked; F.toastError(err); });
    });
    return el("label", { class: "check prow__toggle" }, [input, el("span", { text: label })]);
  }
  function row(p) {
    var busy = syncing(p);
    var status = busy ? el("span", { class: "prow__status is-syncing", role: "status", text: "Syncing…" })
               : p.sync_error ? el("span", { class: "prow__status is-error", title: p.sync_error, text: p.sync_error })
               : el("span", { class: "prow__status", text: p.synced_at ? "Synced " + ago(p.synced_at) : "Waiting for its first sync" });
    var li = el("li", { class: "prow", draggable: "true", "data-id": p.id }, [
      el("span", { class: "prow__grip", "aria-hidden": "true", title: "Drag to reorder" }),
      iconOf(p),
      el("div", { class: "prow__main" }, [
        el("div", { class: "prow__title" }, [
          el("strong", { text: p.name }),
          el("a", { class: "hint prow__slug", href: p.page_url, target: "_blank", rel: "noopener", text: p.page_url })
        ]),
        p.tagline ? el("p", { class: "hint prow__tagline", text: p.tagline }) : null,
        el("div", { class: "prow__sources" }, sources(p).concat([status]))
      ]),
      el("div", { class: "prow__controls" }, [
        toggle(p, "visible", "Shown"),
        toggle(p, "featured", "Featured"),
        el("div", { class: "prow__buttons" }, [
          el("button", { class: "btn btn--xs", type: "button", text: "Edit", "data-edit": true, onclick: function () { openEdit(p); } }),
          el("button", { class: "iconbtn iconbtn--sm" + (busy ? " is-spinning" : ""), type: "button", disabled: busy,
                         title: "Sync this project", "aria-label": "Sync " + p.name,
                         onclick: function () { syncOne(p); } },
             [svg("M20 12a8 8 0 1 1-2.3-5.6M20 4v4.5h-4.5")]),
          el("button", { class: "iconbtn iconbtn--sm", type: "button", title: "Remove from the Hub", "aria-label": "Remove " + p.name,
                         onclick: function () { remove(p); } },
             [svg("M5 7h14M10 7V5h4v2M7 7l1 12h8l1-12")])
        ])
      ])
    ]);
    return li;
  }
  function svg(d) {
    var s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    s.setAttribute("viewBox", "0 0 24 24");
    var path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", d);
    s.appendChild(path);
    return s;
  }
  function render() {
    rows.textContent = "";
    if (!state.projects.length) {
      rows.appendChild(el("li", { class: "hint", text: "No projects yet. Add one, or set the GitHub account below and let the Hub find them." }));
    }
    state.projects.forEach(function (p) { rows.appendChild(row(p)); });
    markEditing();
  }
  function renderRemoved(list) {
    var box = document.getElementById("removed"), ul = document.getElementById("removed-rows");
    box.hidden = !list.length;
    ul.textContent = "";
    list.forEach(function (r) {
      ul.appendChild(el("li", { class: "manage-row" }, [
        el("span", { text: r.name + (r.github_repo ? " · " + r.github_repo : "") }),
        el("button", { class: "btn btn--xs", type: "button", text: "Bring back", onclick: function () { restore(r.id); } })
      ]));
    });
  }
  function loadProjects() {
    return call("GET", "/api/v1/projects").then(function (data) {
      state.projects = data.projects;
      if (data.sync) followSyncAll(data.sync, false);
      render();
      renderRemoved(data.removed);
      followRows();
    }, F.toastError);
  }
  function syncing(p) {
    return state.syncingAll || !!(p.job && (p.job.status === "queued" || p.job.status === "running"));
  }
  // Follows each project's own sync that is running, then shows its result.
  function followRows() {
    state.projects.forEach(function (p) {
      if (!p.job || state.following[p.job.id] || !(p.job.status === "queued" || p.job.status === "running")) return;
      state.following[p.job.id] = true;
      followJob(p.job, function () { delete state.following[p.job.id]; loadProjects(); });
    });
  }
  function syncOne(p) {
    p.job = { status: "queued" };
    render();
    call("POST", "/api/v1/projects/" + p.id + "/sync").then(function (data) {
      p.job = data.job;
      followRows();
    }, function (err) { p.job = null; render(); F.toastError(err); });
  }
  function remove(p) {
    call("DELETE", "/api/v1/projects/" + p.id).then(function () {
      if (state.editing && state.editing.id === p.id) { editSaved = editState(); closeEdit(); }
      loadProjects();
      F.toast(p.name + " is off the Hub.", "Undo", function () { restore(p.id); });
    }, F.toastError);
  }
  function restore(id) {
    call("POST", "/api/v1/projects/" + id + "/restore").then(loadProjects, F.toastError);
  }

  // Dragging a row reorders the list at once and saves the order.
  var dragged = null;
  rows.addEventListener("dragstart", function (e) {
    dragged = e.target.closest(".prow");
    if (dragged) { dragged.classList.add("is-dragging"); e.dataTransfer.effectAllowed = "move"; }
  });
  rows.addEventListener("dragover", function (e) {
    var over = e.target.closest(".prow");
    if (!dragged || !over || over === dragged) return;
    e.preventDefault();
    var r = over.getBoundingClientRect();
    rows.insertBefore(dragged, e.clientY > r.top + r.height / 2 ? over.nextSibling : over);
  });
  rows.addEventListener("dragend", function () {
    if (!dragged) return;
    dragged.classList.remove("is-dragging");
    dragged = null;
    var ids = Array.prototype.map.call(rows.querySelectorAll(".prow"), function (li) { return +li.getAttribute("data-id"); });
    call("POST", "/api/v1/projects/order", { ids: ids }).then(function () {
      state.projects.sort(function (a, b) { return ids.indexOf(a.id) - ids.indexOf(b.id); });
    }, function (err) { F.toastError(err); loadProjects(); });
  });

  /* ————— Editing one ————— */
  // Each with its panel group: what it shows (text) or how it looks (look).
  // The tagline and headline each have one source, which their labels name.
  var FIELDS = [
    ["name", "Name", "text", "text"], ["tagline", "GitHub tagline", "text", "text"],
    ["headline", "Flatout site headline", "text", "text"],
    ["description", "Description", "textarea", "text"], ["color", "Color", "color", "look"],
    ["color_dark", "Color in dark mode", "color", "look"], ["icon", "Icon", "image", "look"],
    ["screenshot", "Screenshot", "image", "look"], ["screenshot_dark", "Screenshot in dark mode", "image", "look"],
    ["gallery", "More screenshots", "gallery", "look"]
  ];
  var GALLERY_MAX = 6;
  var editForm = document.getElementById("edit-form");
  var linkSel = document.getElementById("ed-link");
  function syncLinkField() { document.getElementById("ed-link-url-field").hidden = linkSel.value !== "custom"; }
  linkSel.addEventListener("change", syncLinkField);

  // Every field holds its real value as editable text. While it follows the
  // project's sources (data-follows) it says so; writing in it, or clearing
  // it, makes the value the owner's own, empty included, and "Follow the
  // sources" hands it back.
  function followable(input, labelEl, from, onReset, hideEmptyReset) {
    var tag = el("span", { class: "follow-tag", text: "Synced" });
    var reset = el("button", { class: "link hint", type: "button", text: "Follow the sources" });
    var resetting = false;
    function show() {
      var follows = input.dataset.follows === "1";
      tag.hidden = !follows;
      reset.hidden = follows || (hideEmptyReset && !from);
    }
    reset.addEventListener("click", function () {
      resetting = true;
      input.value = from;
      input.dataset.follows = "1";
      if (onReset) onReset();
      input.dispatchEvent(new Event("input", { bubbles: true }));
      resetting = false;
      show();
    });
    input.addEventListener("input", function () {
      if (resetting) return;
      input.dataset.follows = "";
      show();
    });
    input.addEventListener("follows", show);   // set from outside, as the dark-mode switch does
    show();
    labelEl.appendChild(document.createTextNode(" "));
    labelEl.appendChild(tag);
    labelEl.appendChild(reset);
    return function () { input.dataset.follows = ""; show(); };
  }
  // Up to six more screenshots, shown under the main one: a list kept as
  // JSON in a hidden input, so it saves, follows its sources and counts as a
  // change like any other field. Drawn as thumbnails to drag into order,
  // each with a remove button, and an Add tile that opens the chooser.
  function galleryField(p, f) {
    var from = JSON.stringify(p.sources.gallery || []);
    var has = Object.prototype.hasOwnProperty.call(p.overrides, "gallery");
    var input = el("input", { type: "hidden", "data-key": "gallery", id: "ed-f-gallery" });
    input.value = has ? JSON.stringify(p.overrides.gallery || []) : from;
    input.dataset.follows = has ? "" : "1";
    var labelEl = el("span", { class: "field-label" }, [el("span", { id: "ed-f-gallery-name", text: f[1] })]);
    var grid = el("ul", { class: "shots", "aria-labelledby": "ed-f-gallery-name" });
    var count = el("p", { class: "hint" });
    // The chooser writes each picture it is given here; the list takes it.
    var adder = el("input", { type: "hidden" });
    function list() { try { var v = JSON.parse(input.value || "[]"); return Array.isArray(v) ? v : []; } catch (_) { return []; } }
    function set(next) {
      input.value = JSON.stringify(next);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }
    var dragged = null;
    function draw() {
      var shots = list();
      grid.textContent = "";
      shots.forEach(function (url, i) {
        var li = el("li", { class: "shots__item", draggable: "true", "data-i": i }, [
          el("img", { src: url, alt: "", loading: "lazy" }),
          el("button", { class: "shots__remove", type: "button", "aria-label": "Remove screenshot " + (i + 1),
                         title: "Remove", onclick: function () { set(list().filter(function (_, j) { return j !== i; })); } },
             [svg("M6 6l12 12M18 6 6 18")])
        ]);
        li.addEventListener("dragstart", function (e) { dragged = i; li.classList.add("is-dragging"); e.dataTransfer.effectAllowed = "move"; });
        li.addEventListener("dragend", function () { dragged = null; li.classList.remove("is-dragging"); });
        li.addEventListener("dragover", function (e) { if (dragged !== null) e.preventDefault(); });
        li.addEventListener("drop", function (e) {
          e.preventDefault();
          if (dragged === null || dragged === i) return;
          var next = list(), moved = next.splice(dragged, 1)[0];
          next.splice(i, 0, moved);
          dragged = null;
          set(next);
        });
        grid.appendChild(li);
      });
      if (shots.length < GALLERY_MAX) {
        grid.appendChild(el("li", { class: "shots__item shots__item--add" }, [
          el("button", { type: "button", "aria-label": "Add a screenshot", onclick: function () { openChooser(p, f, adder); } },
             [svg("M12 5v14M5 12h14"), el("span", { text: "Add" })])
        ]));
      }
      count.textContent = shots.length
        ? shots.length + " of " + GALLERY_MAX + ", under the main screenshot. Drag to reorder."
        : "None. Up to " + GALLERY_MAX + " show under the main screenshot.";
    }
    // The chooser stays open for the gallery: each picture clicked there goes
    // in, or out again if it was in. Says whether it is in now.
    adder.toggle = function (url) {
      var shots = list(), at = shots.indexOf(url);
      if (at !== -1) { shots.splice(at, 1); set(shots); return false; }
      if (url === mainShot()) { F.toast("That's the main screenshot: it shows above these already.", null, null, true); return false; }
      if (shots.length >= GALLERY_MAX) { F.toast("Six at most: remove one first.", null, null, true); return false; }
      set(shots.concat([url]));
      return true;
    };
    function mainShot() { return (editForm.querySelector('[data-key="screenshot"]') || {}).value || ""; }
    adder.addEventListener("input", function () {
      var url = adder.value.trim(), shots = list();
      adder.value = "";
      if (url && url !== mainShot() && shots.indexOf(url) === -1 && shots.length < GALLERY_MAX) set(shots.concat([url]));
    });
    input.addEventListener("input", draw);
    followable(input, labelEl, from);
    draw();
    return el("div", { class: "field" }, [labelEl, input, grid, count]);
  }
  function overrideField(p, f) {
    if (f[2] === "gallery") return galleryField(p, f);
    var key = f[0], kind = f[2], from = p.sources[key] || "";
    var has = Object.prototype.hasOwnProperty.call(p.overrides, key);
    var input = kind === "textarea" ? el("textarea", { rows: 5, "data-key": key, placeholder: "Empty. Markdown works here." })
                                    : el("input", { "data-key": key, placeholder: "Empty", spellcheck: "false" });
    input.id = "ed-f-" + key;
    input.value = has ? (p.overrides[key] || "") : from;
    input.dataset.follows = has ? "" : "1";
    input.setAttribute("aria-labelledby", "ed-f-" + key + "-name");
    var labelEl = el("span", { class: "field-label" }, [el("span", { id: "ed-f-" + key + "-name", text: f[1] })]);
    var parts = [input], showThumb = null, picker = null;
    if (kind === "color") {
      picker = el("input", { type: "color", class: "color-swatch", "aria-label": f[1] });
      var syncPicker = function () { if (/^#[0-9a-f]{6}$/i.test(input.value)) picker.value = input.value; };
      picker.value = /^#[0-9a-f]{6}$/i.test(input.value) ? input.value : "#2f5bea";
      input.addEventListener("input", syncPicker);
      parts = [el("span", { class: "color-row" }, [picker, input])];
    }
    if (kind === "image") {
      var thumb = el("button", { class: "image-thumb" + (key === "icon" ? " image-thumb--icon" : ""), type: "button",
                                 title: "Choose from the repository", "aria-label": "Choose the " + f[1].toLowerCase() });
      showThumb = function () {
        var url = input.value.trim();
        thumb.textContent = "";
        thumb.classList.toggle("is-empty", !url);
        if (url) thumb.appendChild(el("img", { src: url, alt: "" }));
      };
      thumb.addEventListener("click", function () { openChooser(p, f, input); });
      input.addEventListener("input", showThumb);
      input.addEventListener("change", showThumb);
      showThumb();
      parts = [el("span", { class: "image-row" }, [thumb, input,
        el("button", { class: "btn btn--xs image-row__choose", type: "button", text: "Choose…",
                       onclick: function () { openChooser(p, f, input); } })])];
    }
    var own = followable(input, labelEl, from);
    if (picker) picker.addEventListener("input", function () {
      input.value = picker.value;
      own();
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
    // Tied to its input, which is named by the title alone: the buttons
    // before it in the label would otherwise take the label, or lend the
    // input their words.
    return el("label", { class: "field", for: input.id }, [labelEl].concat(parts));
  }
  // Opens the side panel on a project, or moves it to another one; with
  // unsaved changes it stays put and points at the save bar instead, unless
  // `force` (Discard, or after a save).
  function openEdit(p, force) {
    if (!force && state.editing && state.editing.id !== p.id && guardPanel()) return;
    state.editing = p;
    markEditing();
    document.getElementById("ed-slug").value = p.slug;
    linkSel.value = p.link_to;
    document.getElementById("ed-link-url").value = p.link_url || "";
    linkField("ed-repo", p.repo_setting, p.github_repo, p.sources.github_repo || "");
    linkField("ed-site", p.site_setting, p.site_url, p.sources.site_url || "");
    showBranches(p);
    document.getElementById("ed-view").href = p.page_url;
    var text = document.getElementById("ed-text"), look = document.getElementById("ed-look");
    text.textContent = look.textContent = "";
    FIELDS.forEach(function (f) {
      var field = overrideField(p, f);
      (f[3] === "text" ? text : look).appendChild(field);
      if (f[0] === "color_dark") look.insertBefore(darkSwitch(p, field, look), field);
    });
    showIdentity(p);
    syncLinkField();
    showError("edit-error", null);
    document.getElementById("ed-log").textContent = p.sync_error || (p.synced_at ? "Synced " + ago(p.synced_at) + " without a problem." : "Not synced yet.");
    editSaved = editState();
    checkDirty();
    if (!panelOpen()) {
      editPanel.inert = false;
      editPanel.classList.add("is-open");
      editPanel.focus({ preventScroll: true });
    }
    editPanel.querySelector(".side-panel__body").scrollTop = 0;
  }
  // The branch the version and releases come from: every one, or one of the
  // repository's. The one in use is there at once; the others are asked for
  // once per repository, since each answer counts against GitHub's limit.
  var branchField = document.getElementById("ed-branch-field");
  var branchSel = document.getElementById("ed-branch");
  var branchesOf = {};
  function showBranches(p) {
    function fill(names) {
      var value = names ? branchSel.value : p.release_branch;
      names = names || [];
      if (p.release_branch && names.indexOf(p.release_branch) === -1) names = [p.release_branch].concat(names);
      branchSel.textContent = "";
      branchSel.appendChild(el("option", { value: "", text: "Every branch" }));
      names.forEach(function (name) { branchSel.appendChild(el("option", { value: name, text: name })); });
      branchSel.value = value;
    }
    showError("ed-branch-error", null);
    fill(null);
    syncBranchField();
    if (!p.github_repo) return;
    if (branchesOf[p.github_repo]) { fill(branchesOf[p.github_repo]); return; }
    call("GET", "/api/v1/projects/" + p.id + "/branches").then(function (data) {
      branchesOf[p.github_repo] = data.branches;
      if (state.editing === p) fill(data.branches);
    }, function (err) { if (state.editing === p) showError("ed-branch-error", err); });
  }
  // The branches are the saved repository's: with another one typed in, the
  // choice waits until that is saved.
  function sameRepo() {
    var p = state.editing;
    return !!p && !!p.github_repo && document.getElementById("ed-repo").value.trim() === p.github_repo;
  }
  function syncBranchField() { branchField.hidden = !sameRepo(); }
  editForm.addEventListener("input", syncBranchField);

  // One color for both modes, or a second one for dark mode. Off, the dark
  // color is set by hand to empty, which the Hub reads as "the same".
  // Turning it back the way the panel opened restores what it had, so a
  // round trip leaves nothing to save.
  function darkSwitch(p, field, look) {
    var input = field.querySelector('[data-key="color_dark"]');
    var light = look.querySelector('[data-key="color"]');
    var start = { value: input.value, follows: input.dataset.follows };
    var cleared = Object.prototype.hasOwnProperty.call(p.overrides, "color_dark") && !p.overrides.color_dark;
    var startOn = !cleared && p.color_dark.toLowerCase() !== p.color.toLowerCase();
    var sw = el("input", { type: "checkbox", class: "switch" });
    sw.checked = startOn;
    field.hidden = !startOn;
    sw.addEventListener("change", function () {
      var back = sw.checked === startOn;
      input.value = back ? start.value : sw.checked ? (light.value.trim() || p.color) : "";
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dataset.follows = back ? start.follows : "";
      input.dispatchEvent(new Event("follows"));
      input.dispatchEvent(new Event("change", { bubbles: true }));
      field.hidden = !sw.checked;
    });
    return el("label", { class: "check dark-switch" }, [sw, el("span", { text: "A different color in dark mode" })]);
  }
  function panelOpen() { return editPanel.classList.contains("is-open"); }
  // The panel's header: the project's icon and name as the fields have them
  // now, its address, and how its last sync went.
  function showIdentity(p) {
    var nameInput = editForm.querySelector('[data-key="name"]');
    var iconInput = editForm.querySelector('[data-key="icon"]');
    var colorInput = editForm.querySelector('[data-key="color"]');
    var nameEl = document.getElementById("ed-identity-name");
    var iconEl = document.getElementById("ed-identity-icon");
    var meta = document.getElementById("ed-identity-meta");
    function draw() {
      var name = nameInput.value.trim() || p.slug;
      nameEl.textContent = name;
      iconEl.textContent = "";
      var url = iconInput.value.trim();
      iconEl.classList.toggle("is-letter", !url);
      iconEl.style.background = url ? "" : (/^#[0-9a-f]{6}$/i.test(colorInput.value) ? colorInput.value : p.color);
      iconEl.appendChild(url ? el("img", { src: url, alt: "" }) : el("span", { text: name.charAt(0).toUpperCase() }));
    }
    [nameInput, iconInput, colorInput].forEach(function (input) {
      input.addEventListener("input", draw);
      input.addEventListener("change", draw);
    });
    iconEl.onclick = function () { openChooser(p, FIELDS[6], iconInput); };
    meta.textContent = "";
    meta.appendChild(el("a", { href: p.page_url, target: "_blank", rel: "noopener", text: p.page_url }));
    meta.appendChild(el("span", {
      class: p.sync_error ? "is-error" : null,
      text: p.sync_error ? "Last sync failed" : p.synced_at ? "Synced " + ago(p.synced_at) : "Not synced yet"
    }));
    draw();
  }
  function closeEdit() {
    if (!panelOpen() || guardPanel()) return;
    var id = state.editing && state.editing.id;
    editPanel.classList.remove("is-open");
    editPanel.inert = true;
    state.editing = null;
    markEditing();
    // Back to the row's Edit button, for the keyboard.
    var back = rows.querySelector('.prow[data-id="' + id + '"] [data-edit]');
    if (back && editPanel.contains(document.activeElement)) back.focus({ preventScroll: true });
    else if (editPanel.contains(document.activeElement)) document.activeElement.blur();
  }
  // The row open in the panel stands out in the list.
  function markEditing() {
    rows.querySelectorAll(".prow").forEach(function (li) {
      var on = !!state.editing && String(state.editing.id) === li.getAttribute("data-id");
      li.classList.toggle("is-editing", on);
      if (on) li.setAttribute("aria-current", "true"); else li.removeAttribute("aria-current");
    });
  }

  // The repository and the site work the same way: the value in use, as
  // text; cleared, the project has none ("none"); following, whatever its
  // other source names.
  function linkField(id, setting, current, from) {
    var input = document.getElementById(id);
    var labelEl = input.closest(".field").querySelector(".field-label");
    labelEl.querySelectorAll(".follow-tag, .link").forEach(function (n) { n.remove(); });
    var fresh = input.cloneNode(true);          // drop the last project's listeners
    input.parentNode.replaceChild(fresh, input);
    fresh.value = setting === "none" ? "" : current;
    fresh.placeholder = "None";
    fresh.dataset.follows = setting ? "" : "1";
    // Nothing else names one: following would leave it with none, so there
    // is nothing to hand back to.
    followable(fresh, labelEl, from, null, true);
  }
  function linkValue(id) {
    var input = document.getElementById(id);
    return input.dataset.follows === "1" ? "" : (input.value.trim() || "none");
  }

  /* ————— Saving it: a bar that appears with the first change ————— */
  // Every field's value, to tell an edited form from the one opened. Closing
  // the panel, or moving it to another project, with changes in it keeps it
  // where it is and points at the bar instead, so a change is never lost by
  // the close button, Escape or another row's Edit.
  var editPanel = document.getElementById("edit-panel");
  var saveBar = document.getElementById("ed-savebar");
  var saveState = document.getElementById("ed-save-state");
  var editSaved = "";
  function editState() {
    var values = ["ed-slug", "ed-link", "ed-link-url", "ed-repo", "ed-branch", "ed-site"].map(function (id) {
      var input = document.getElementById(id);
      return input.value.trim() + (input.dataset.follows === "1" ? "\u0001" : "");
    });
    editForm.querySelectorAll("[data-key]").forEach(function (input) {
      values.push(input.value.trim() + (input.dataset.follows === "1" ? "\u0001" : ""));
    });
    return JSON.stringify(values);
  }
  function isDirty() { return panelOpen() && editState() !== editSaved; }
  function checkDirty() {
    var dirty = editState() !== editSaved;
    saveBar.hidden = !dirty;
    saveBar.classList.remove("is-nudged");
    if (dirty) saveState.textContent = "Unsaved changes";
    else showError("edit-error", null);
  }
  editForm.addEventListener("input", checkDirty);
  editForm.addEventListener("change", checkDirty);
  document.getElementById("ed-discard").addEventListener("click", function () { openEdit(state.editing, true); });
  document.getElementById("ed-close").addEventListener("click", closeEdit);
  document.addEventListener("keydown", function (e) {
    // Escape belongs to an open dialog (the chooser) first.
    if (e.key === "Escape" && panelOpen() && !document.querySelector("dialog[open]")) closeEdit();
  });
  function guardPanel() {
    if (!isDirty()) return false;
    saveState.textContent = "Save or discard your changes first";
    saveBar.classList.remove("is-nudged");
    void saveBar.offsetWidth;            // restart the nudge
    saveBar.classList.add("is-nudged");
    return true;
  }
  /* ————— Choosing a picture: what the sources offer and the repository's files ————— */
  var chooser = document.getElementById("chooser-modal");
  var chooserBody = document.getElementById("chooser-body");
  var chooserFilter = document.getElementById("chooser-filter");
  var chooserFile = document.getElementById("chooser-file");
  var choosing = null;   // { p, key, label, input }

  function openChooser(p, f, input) {
    choosing = { p: p, key: f[0], label: f[1], input: input };
    document.getElementById("chooser-title").textContent = f[0] === "gallery" ? "Add screenshots for " + p.name
      : "Choose the " + f[1].toLowerCase() + " for " + p.name;
    chooserFile.multiple = f[0] === "gallery";     // several uploads at once, each added in turn
    chooserFile.closest("label").querySelector(".btn-label").textContent = f[0] === "gallery" ? "Upload" : "Upload one";
    chooser.classList.toggle("is-icons", f[0] === "icon");
    chooserFilter.value = "";
    chooserBody.textContent = "";
    chooserBody.appendChild(el("p", { class: "hint chooser-loading" }, [
      el("span", { class: "spinner", "aria-hidden": "true" }),
      p.github_repo ? "Looking through " + p.github_repo + "…" : "Looking at its sources…"]));
    F.openDialog("chooser-modal");
    var asked = choosing;
    call("GET", "/api/v1/projects/" + p.id + "/images?for=" + f[0]).then(function (data) {
      if (choosing === asked) fillChooser(data);
    }, function (err) {
      if (choosing !== asked) return;
      chooserBody.textContent = "";
      chooserBody.appendChild(el("p", { class: "form-error", text: err.message }));
    });
  }
  function fillChooser(data) {
    var c = choosing, current = c.input.value.trim(), fromSources = c.p.sources[c.key] || "";
    chooserBody.textContent = "";
    // For the gallery, the pictures it already has show as chosen.
    var taken = null;
    if (c.key === "gallery") {
      try { taken = JSON.parse(editForm.querySelector('[data-key="gallery"]').value || "[]"); } catch (_) { taken = []; }
    }
    if (c.key !== "gallery") {     // the gallery's own Follow the sources is in the panel
      var auto = [{ url: fromSources, label: fromSources ? "Follow the sources" : "Follow the sources (none yet)",
                    auto: true }];
      chooserBody.appendChild(group("Automatic", "Whatever the sources say, now and after later syncs.", auto));
    }
    if (data.sources.length) {
      chooserBody.appendChild(group("From its sources", "", data.sources.map(function (x) {
        return { url: x.url, label: x.label };
      })));
    }
    if (data.error) chooserBody.appendChild(el("p", { class: "hint", text: data.error }));
    if (data.repo && !data.error) {
      var likely = data.likely.map(function (x) { return { url: x.url, path: x.path }; });
      chooserBody.appendChild(likely.length
        ? group("Likely in " + data.repo, "", likely)
        : el("p", { class: "hint", text: "Nothing in " + data.repo + " looks like " +
                    (c.key === "icon" ? "an icon" : "a screenshot") + " by its name; every picture is below." }));
      if (data.others.length) {
        var more = el("details", { class: "chooser-more" }, [
          el("summary", { text: "Every other picture in " + data.repo + " (" + (data.others.length + (data.more || 0)) + ")" })]);
        more.appendChild(group("", data.more ? "The first " + data.others.length + " by path." : "",
                               data.others.map(function (x) { return { url: x.url, path: x.path }; })));
        more.open = !likely.length;
        chooserBody.appendChild(more);
      } else if (!likely.length) {
        chooserBody.appendChild(el("p", { class: "hint", text: data.repo + " has no pictures." }));
      }
    }
    function group(title, hint, items) {
      var grid = el("div", { class: "chooser-grid" }, items.map(function (item) {
        return tile(item, item.auto ? !current : taken ? taken.indexOf(item.url) !== -1 : (current && item.url === current));
      }));
      return el("section", { class: "chooser-group" }, [
        title ? el("h4", { class: "setting-label", text: title }) : null,
        hint ? el("p", { class: "hint", text: hint }) : null, grid]);
    }
    applyFilter();
  }
  function tile(item, selected) {
    var name = item.path ? item.path.split("/").pop() : item.label;
    var size = el("span", { class: "chooser-tile__size" });
    var pic = el("span", { class: "chooser-tile__pic" + (item.auto ? " is-auto" : "") });
    if (item.url) {
      var img = el("img", { src: item.url, alt: "", loading: "lazy", decoding: "async" });
      img.addEventListener("load", function () {
        if (img.naturalWidth) size.textContent = img.naturalWidth + " × " + img.naturalHeight;
      });
      img.addEventListener("error", function () { btn.classList.add("is-broken"); size.textContent = "Doesn't load"; });
      pic.appendChild(img);
    }
    var btn = el("button", { class: "chooser-tile" + (selected ? " is-selected" : ""), type: "button",
                             title: item.path || item.url || item.label, "data-path": (item.path || item.label || "").toLowerCase() }, [
      pic,
      el("span", { class: "chooser-tile__name", text: name }),
      item.path && item.path.indexOf("/") > -1
        ? el("span", { class: "chooser-tile__path", text: item.path.slice(0, item.path.lastIndexOf("/")) }) : null,
      size
    ]);
    btn.dataset.url = item.url || "";
    btn.addEventListener("click", function () {
      if (choosing.input.toggle) {
        var on = choosing.input.toggle(item.url);
        // The same picture can be listed twice (a source, and its file): both show it.
        chooserBody.querySelectorAll(".chooser-tile").forEach(function (other) {
          if (other.dataset.url === item.url) other.classList.toggle("is-selected", on);
        });
        return;
      }
      choose(item.auto ? "" : item.url);
    });
    return btn;
  }
  function choose(url) {
    var input = choosing.input;
    input.value = url;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    F.closeDialog(chooser);
  }
  function applyFilter() {
    var q = chooserFilter.value.trim().toLowerCase();
    chooserBody.querySelectorAll(".chooser-tile").forEach(function (t) {
      t.hidden = !!q && t.getAttribute("data-path").indexOf(q) === -1;
    });
    if (q) chooserBody.querySelectorAll(".chooser-more").forEach(function (d) { d.open = true; });
  }
  chooserFilter.addEventListener("input", applyFilter);
  chooserFile.addEventListener("change", function () {
    var files = [].slice.call(chooserFile.files), label = chooserFile.closest("label");
    if (!files.length || !choosing) return;
    var input = choosing.input;
    F.setBusy(label, true);
    // One after another, each given to the field as it lands; the window
    // closes once all are in, or stays open on the first that fails.
    (function next() {
      var file = files.shift();
      if (!file) { F.setBusy(label, false); chooserFile.value = ""; F.closeDialog(chooser); return; }
      var form = new FormData();
      form.append("file", file);
      call("POST", "/api/v1/media", form).then(function (d) {
        input.value = d.media.url;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        next();
      }, function (err) { F.setBusy(label, false); chooserFile.value = ""; F.toastError(err); });
    })();
  });

  editForm.addEventListener("submit", function (e) {
    e.preventDefault();
    var p = state.editing, overrides = {}, btn = document.getElementById("ed-save");
    F.setBusy(btn, true);
    editForm.querySelectorAll("[data-key]").forEach(function (input) {
      var key = input.getAttribute("data-key");
      overrides[key] = input.dataset.follows === "1" ? null
        : key === "gallery" ? JSON.parse(input.value || "[]")
        : (input.tagName === "TEXTAREA" ? input.value : input.value.trim());
    });
    var changes = {
      slug: document.getElementById("ed-slug").value.trim(),
      link_to: linkSel.value,
      link_url: document.getElementById("ed-link-url").value.trim(),
      github_repo: linkValue("ed-repo"),
      site_url: linkValue("ed-site"),
      overrides: overrides
    };
    if (sameRepo()) changes.release_branch = branchSel.value;
    call("PATCH", "/api/v1/projects/" + p.id, changes).then(function (data) {
      F.setBusy(btn, false);
      // The panel stays open on what the Hub made of it, and the row beside
      // it shows the change: no toast needed.
      openEdit(data.project, true);
      loadProjects();
    }, function (err) {
      F.setBusy(btn, false);
      saveState.textContent = "Not saved";
      showError("edit-error", err);
    });
  });

  /* ————— Adding one ————— */
  document.getElementById("add-form").addEventListener("submit", function (e) {
    e.preventDefault();
    add({ github_repo: document.getElementById("add-repo").value.trim(), site_url: document.getElementById("add-site").value.trim() },
        function (err) { showError("add-error", err); });
  });
  function add(body, onError, btn) {
    return call("POST", "/api/v1/projects", body).then(function (data) {
      F.toast(data.project.name + " added. It fills in as it syncs.");
      document.getElementById("add-form").reset();
      showError("add-error", null);
      if (btn) { btn.disabled = true; btn.textContent = "Added"; }
      loadProjects();
    }, onError || F.toastError);
  }
  var addDialog = document.getElementById("add-modal");
  new MutationObserver(function () { if (addDialog.open) loadRepos(); }).observe(addDialog, { attributes: true, attributeFilter: ["open"] });
  function loadRepos() {
    var list = document.getElementById("repo-list");
    call("GET", "/api/v1/github/repos").then(function (data) {
      document.getElementById("pick-owner").textContent = data.user + " on GitHub";
      list.textContent = "";
      data.repos.forEach(function (r) {
        var added = !!r.project_id;
        var btn = el("button", { class: "btn btn--xs", type: "button", text: added ? "Added" : "Add", disabled: added });
        btn.addEventListener("click", function () { add({ github_repo: r.full_name }, null, btn); });
        list.appendChild(el("li", { class: "manage-row repo-row" }, [
          el("div", {}, [el("strong", { text: r.name }),
                         r.fork ? el("span", { class: "chip chip--muted", text: "fork" }) : null,
                         r.archived ? el("span", { class: "chip chip--muted", text: "archived" }) : null,
                         r.description ? el("p", { class: "hint", text: r.description }) : null]),
          btn
        ]));
      });
    }, function (err) {
      list.textContent = "";
      list.appendChild(el("li", { class: "hint", text: err.message }));
    });
  }

  /* ————— GitHub and syncing ————— */
  var form = document.getElementById("hub-settings");
  var secret = "";
  function fill(s) {
    document.getElementById("gh-user").value = s.github_user;
    document.getElementById("gh-token").value = "";
    document.getElementById("gh-token-state").textContent = s.has_token ? "· set; type a new one to replace it, or a space to remove it" : "";
    document.getElementById("gh-auto").value = s.github_auto;
    document.getElementById("gh-topic").value = s.github_topic;
    document.getElementById("gh-topic-field").hidden = s.github_auto !== "topic";
    document.getElementById("gh-minutes").value = s.worker_minutes;
    document.getElementById("gh-webhooks").checked = s.github_webhooks;
    var url = document.getElementById("hub-url");
    url.value = s.public_url;
    url.placeholder = s.detected_url;
    document.getElementById("hook-github").textContent = s.hooks.github;
    document.getElementById("hook-flatout").textContent = s.hooks.flatout;
    secret = s.webhook_secret || "";
  }
  document.getElementById("gh-auto").addEventListener("change", function (e) {
    document.getElementById("gh-topic-field").hidden = e.target.value !== "topic";
  });
  document.getElementById("hook-secret-show").addEventListener("click", function (e) {
    document.getElementById("hook-secret").textContent = secret || "Only an admin, signed in, sees it.";
    e.target.hidden = true;
  });
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var body = {
      github_user: document.getElementById("gh-user").value.trim(),
      github_auto: document.getElementById("gh-auto").value,
      github_topic: document.getElementById("gh-topic").value.trim(),
      github_webhooks: document.getElementById("gh-webhooks").checked,
      public_url: document.getElementById("hub-url").value.trim(),
      worker_minutes: document.getElementById("gh-minutes").value
    };
    var token = document.getElementById("gh-token").value;
    if (token) body.github_token = token.trim();
    call("PATCH", "/api/v1/hub/settings", body).then(function (s) {
      fill(s);
      showError("hub-settings-error", null);
      F.toast("Saved. The next sync uses it.");
    }, function (err) { showError("hub-settings-error", err); });
  });

  call("GET", "/api/v1/hub/settings").then(fill, F.toastError);
  loadProjects().then(function () { F.openFromHash(state.projects, openEdit); });
})();
