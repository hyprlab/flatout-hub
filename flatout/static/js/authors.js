/* Authors: every byline, opening an editor for its profile (Ghost's staff
   profile): name, address, picture, cover, bio, location, website, social
   links and meta data. */
(function () {
  "use strict";
  var F = window.Flatout;
  var rows = document.getElementById("author-rows");
  var modal = document.getElementById("author-modal");
  var form = document.getElementById("author-form");
  var authors = [], editing = null;

  function send(method, url, body) {
    return F.request(url, { method: method, headers: { "Content-Type": "application/json", "X-CSRF": F.csrf,
                                                       "Accept": "application/json" },
                            body: body === undefined ? undefined : JSON.stringify(body) });
  }
  function draw() {
    rows.textContent = "";
    authors.forEach(function (a) {
      var li = document.createElement("li");
      li.className = "post-row";
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "post-row__main tag-row author-row";
      var pic = document.createElement(a.profile_image ? "img" : "span");
      pic.className = "author-pic";
      if (a.profile_image) { pic.src = a.profile_image; pic.alt = ""; } else { pic.textContent = a.name.slice(0, 1).toUpperCase(); }
      var text = document.createElement("span");
      var strong = document.createElement("strong");
      strong.textContent = a.name;
      var meta = document.createElement("span");
      meta.className = "hint";
      meta.textContent = "/author/" + a.slug + (a.user_id ? " · signs in here" : " · byline only");
      text.append(strong, meta);
      btn.append(pic, text);
      btn.addEventListener("click", function () { open(a); });
      li.appendChild(btn);
      rows.appendChild(li);
    });
  }
  function load() { return F.get("/api/v1/authors").then(function (d) { authors = d.authors; draw(); }).catch(F.toastError); }
  function open(a) {
    editing = a || null;
    form.reset();
    document.getElementById("author-title").textContent = a ? a.name : "New author";
    Array.prototype.forEach.call(form.elements, function (el) {
      if (el.name && a && a[el.name] != null) el.value = a[el.name];
    });
    document.getElementById("author-view").hidden = !a;
    if (a) document.getElementById("author-view").href = a.url;
    document.getElementById("author-delete").hidden = !a || !!a.user_id;
    document.getElementById("author-error").hidden = true;
    F.openDialog("author-modal");
  }
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var body = {};
    Array.prototype.forEach.call(form.elements, function (el) { if (el.name) body[el.name] = el.value; });
    if (!body.slug) delete body.slug;
    (editing ? send("PATCH", "/api/v1/authors/" + editing.id, body) : send("POST", "/api/v1/authors", body))
      .then(function () { F.closeDialog(modal); load(); }, function (err) {
        var el = document.getElementById("author-error");
        el.textContent = err.message;
        el.hidden = false;
      });
  });
  document.getElementById("author-delete").addEventListener("click", function () {
    if (!editing) return;
    send("DELETE", "/api/v1/authors/" + editing.id).then(function () {
      F.closeDialog(modal); F.toast(editing.name + " deleted."); load();
    }, F.toastError);
  });
  document.getElementById("new-author").addEventListener("click", function () { open(null); });
  load().then(function () { F.openFromHash(authors, open); });
})();
