/* Tags, as Ghost lists them: public and internal (a name starting with #),
   each with its post count, opening an editor for its name, address, color,
   description, image, meta data, social cards and code injection. */
(function () {
  "use strict";
  var F = window.Flatout;
  var rows = document.getElementById("tag-rows");
  var modal = document.getElementById("tag-modal");
  var form = document.getElementById("tag-form");
  var kind = "public", tags = [], editing = null;

  function send(method, url, body) {
    return F.request(url, { method: method, headers: { "Content-Type": "application/json", "X-CSRF": F.csrf,
                                                       "Accept": "application/json" },
                            body: body === undefined ? undefined : JSON.stringify(body) });
  }

  function draw() {
    rows.textContent = "";
    var shown = tags.filter(function (t) { return t.visibility === kind; });
    document.getElementById("tags-hint").textContent = kind === "public"
      ? "Shown on posts and with a page each at /tag/<address>."
      : "For organising posts: never shown on the site. Their names start with #.";
    if (!shown.length) {
      var li = document.createElement("li");
      li.className = "hint posts-empty";
      li.textContent = kind === "public" ? "No tags yet. Add them to a post, or make one with New tag." : "No internal tags.";
      rows.appendChild(li);
    }
    shown.forEach(function (t) {
      var li = document.createElement("li");
      li.className = "post-row";
      var a = document.createElement("button");
      a.type = "button";
      a.className = "post-row__main tag-row";
      var strong = document.createElement("strong");
      if (t.accent_color) {
        var dot = document.createElement("span");
        dot.className = "tag-dot";
        dot.style.background = t.accent_color;
        strong.appendChild(dot);
      }
      strong.appendChild(document.createTextNode(t.name));
      var meta = document.createElement("span");
      meta.className = "hint";
      meta.textContent = "/tag/" + t.slug + (t.description ? " · " + t.description : "");
      a.append(strong, meta);
      a.addEventListener("click", function () { open(t); });
      var side = document.createElement("div");
      side.className = "post-row__side";
      var count = document.createElement("a");
      count.className = "post-status";
      count.href = "/admin/posts?tag=" + encodeURIComponent(t.slug);
      count.textContent = t.count.posts + " post" + (t.count.posts === 1 ? "" : "s");
      side.appendChild(count);
      li.append(a, side);
      rows.appendChild(li);
    });
  }
  function load() {
    return F.get("/api/v1/tags").then(function (d) { tags = d.tags; draw(); }).catch(F.toastError);
  }
  function open(t) {
    editing = t || null;
    form.reset();
    document.getElementById("tag-title").textContent = t ? t.name : "New tag";
    Array.prototype.forEach.call(form.elements, function (el) {
      if (el.name && t && t[el.name] != null) el.value = t[el.name];
    });
    document.getElementById("tag-view").hidden = !t || t.visibility !== "public";
    if (t) document.getElementById("tag-view").href = t.url;
    document.getElementById("tag-delete").hidden = !t;
    document.getElementById("tag-error").hidden = true;
    F.openDialog("tag-modal");
  }
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var body = {};
    Array.prototype.forEach.call(form.elements, function (el) { if (el.name) body[el.name] = el.value; });
    if (!body.slug) delete body.slug;
    var req = editing ? send("PATCH", "/api/v1/tags/" + editing.id, body) : send("POST", "/api/v1/tags", body);
    req.then(function () { F.closeDialog(modal); load(); }, function (err) {
      var el = document.getElementById("tag-error");
      el.textContent = err.message;
      el.hidden = false;
    });
  });
  document.getElementById("tag-delete").addEventListener("click", function () {
    if (!editing) return;
    send("DELETE", "/api/v1/tags/" + editing.id).then(function () {
      F.closeDialog(modal);
      F.toast(editing.name + " deleted.");
      load();
    }, F.toastError);
  });
  document.getElementById("new-tag").addEventListener("click", function () { open(null); });
  document.querySelectorAll('input[name="tag-kind"]').forEach(function (r) {
    r.addEventListener("change", function () { if (r.checked) { kind = r.value; draw(); } });
  });
  load().then(function () { F.openFromHash(tags, open); });
})();
