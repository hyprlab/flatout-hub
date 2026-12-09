/* The posts and pages list, after Ghost's: newest first with scheduled
   posts and drafts on top, filters by status, author and tag, a sort, and a
   search by title. Each row opens the editor. */
(function () {
  "use strict";
  var F = window.Flatout;
  var rows = document.getElementById("post-rows");
  var more = document.getElementById("posts-more");
  var params = new URLSearchParams(location.search);
  var state = { kind: params.get("type") === "page" ? "page" : "post", page: 1 };
  var q = function (sel) { return document.querySelector(sel); };

  document.querySelector('input[name="kind"][value="' + state.kind + '"]').checked = true;

  function ago(iso) {
    if (!iso) return "";
    var s = (Date.now() - new Date(iso).getTime()) / 1000;
    var future = s < 0; s = Math.abs(s);
    var units = [["year", 31536000], ["month", 2592000], ["day", 86400], ["hour", 3600], ["minute", 60]];
    for (var i = 0; i < units.length; i++) {
      var n = Math.floor(s / units[i][1]);
      if (n >= 1) return (future ? "in " : "") + n + " " + units[i][0] + (n > 1 ? "s" : "") + (future ? "" : " ago");
    }
    return future ? "in a moment" : "just now";
  }

  function row(p) {
    var li = document.createElement("li");
    li.className = "post-row";
    var a = document.createElement("a");
    a.href = "/admin/posts/" + p.id;
    a.className = "post-row__main";
    var t = document.createElement("strong");
    t.textContent = p.title || "(Untitled)";
    var meta = document.createElement("span");
    meta.className = "hint";
    var by = p.authors.map(function (x) { return x.name; }).join(", ");
    var tag = p.primary_tag ? " in " + p.primary_tag.name : "";
    var when = p.status === "scheduled" ? "Scheduled " + ago(p.published_at)
      : p.status === "published" ? ago(p.published_at) : "Edited " + ago(p.updated_at);
    meta.textContent = (by ? "By " + by : "") + tag + (by || tag ? " · " : "") + when;
    a.append(t, meta);
    var side = document.createElement("div");
    side.className = "post-row__side";
    if (p.featured) {
      var star = document.createElement("span");
      star.className = "post-star"; star.title = "Featured"; star.textContent = "★";
      side.appendChild(star);
    }
    var st = document.createElement("span");
    st.className = "post-status post-status--" + p.status;
    st.textContent = { draft: "Draft", scheduled: "Scheduled", published: "Published" }[p.status] || p.status;
    side.appendChild(st);
    if (p.feature_image) {
      var img = document.createElement("img");
      img.src = p.feature_image; img.alt = ""; img.loading = "lazy";
      side.appendChild(img);
    }
    li.append(a, side);
    return li;
  }

  var timer = null;
  function load(append) {
    if (!append) state.page = 1;
    var qs = new URLSearchParams({ type: state.kind, status: q("#f-status").value, author: q("#f-author").value,
                                   tag: q("#f-tag").value, order: q("#f-order").value, q: q("#f-q").value,
                                   page: String(state.page) });
    F.get("/api/v1/posts?" + qs).then(function (d) {
      if (!append) rows.textContent = "";
      d.posts.forEach(function (p) { rows.appendChild(row(p)); });
      if (!rows.children.length) {
        var li = document.createElement("li");
        li.className = "hint posts-empty";
        li.textContent = state.kind === "page" ? "No pages here yet." : "No posts here yet. Start one with New post.";
        rows.appendChild(li);
      }
      more.hidden = d.meta.page >= d.meta.pages;
    }).catch(F.toastError);
  }

  function setKind(kind) {
    state.kind = kind;
    var newBtn = document.getElementById("new-post");
    newBtn.textContent = kind === "page" ? "New page" : "New post";
    newBtn.href = "/admin/posts/new" + (kind === "page" ? "?type=page" : "");
    var keep = new URLSearchParams();
    if (kind === "page") keep.set("type", "page");
    if (q("#f-tag").value) keep.set("tag", q("#f-tag").value);
    history.replaceState(null, "", keep.toString() ? "?" + keep : location.pathname);
    load();
  }
  document.querySelectorAll('input[name="kind"]').forEach(function (r) {
    r.addEventListener("change", function () { if (r.checked) setKind(r.value); });
  });
  ["#f-status", "#f-author", "#f-tag", "#f-order"].forEach(function (s) { q(s).addEventListener("change", function () { load(); }); });
  q("#f-q").addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(load, 250); });
  document.getElementById("load-more").addEventListener("click", function () { state.page += 1; load(true); });

  var wanted = { tag: params.get("tag"), author: params.get("author") };
  Promise.all([
    F.get("/api/v1/tags").then(function (d) {
      d.tags.forEach(function (t) { q("#f-tag").add(new Option(t.name, t.slug)); });
      if (wanted.tag) q("#f-tag").value = wanted.tag;
    }),
    F.get("/api/v1/authors").then(function (d) {
      d.authors.forEach(function (a) { q("#f-author").add(new Option(a.name, a.slug)); });
      if (wanted.author) q("#f-author").value = wanted.author;
    })
  ]).catch(function () {}).then(function () { setKind(state.kind); });

  /* ————— Importing from Ghost ————— */
  var importForm = document.getElementById("import-form");
  var importLog = document.getElementById("import-log");
  importForm.addEventListener("change", function (e) {
    if (e.target.name !== "import-from") return;
    importForm.querySelectorAll("[data-from]").forEach(function (el) { el.hidden = el.dataset.from !== e.target.value; });
  });
  importForm.addEventListener("submit", function (e) {
    e.preventDefault();
    var from = importForm.querySelector('input[name="import-from"]:checked').value;
    var btn = document.getElementById("import-go");
    var errEl = document.getElementById("import-error");
    errEl.hidden = true;
    var req;
    if (from === "file") {
      var file = importForm.elements.file.files[0];
      if (!file) { errEl.textContent = "Choose the export file first."; errEl.hidden = false; return; }
      var fd = new FormData();
      fd.append("file", file);
      fd.append("site", importForm.elements.site.value.trim());
      req = F.request("/api/v1/import/ghost", { method: "POST", headers: { "X-CSRF": F.csrf, "Accept": "application/json" }, body: fd });
    } else {
      req = F.api("/api/v1/import/ghost", { site: importForm.elements.site.value.trim(), key: importForm.elements.key.value.trim() });
    }
    F.setBusy(btn, true);
    req.then(function (d) {
      importForm.elements.key.value = "";
      importLog.hidden = false;
      importLog.textContent = "Waiting for the import to start…";
      var poll = function () {
        F.get("/api/v1/jobs/" + d.job.id).then(function (j) {
          j = j.job || j;
          importLog.textContent = j.log || (j.status === "running" ? "Importing…" : "Waiting for the import to start…");
          if (j.status === "done" || j.status === "failed") {
            F.setBusy(btn, false);
            if (j.status === "done") { F.toast("Imported from Ghost."); load(); }
            return;
          }
          setTimeout(poll, 1500);
        }).catch(function (err) { F.setBusy(btn, false); F.toastError(err); });
      };
      poll();
    }, function (err) {
      F.setBusy(btn, false);
      errEl.textContent = err.message;
      errEl.hidden = false;
    });
  });
})();
