/* The site's search, after Ghost's: the button in the header, or / or
   Ctrl/Cmd+K, opens it; it looks through /blog/search.json (every published
   post, tag and author) in the browser, as Ghost's search does. */
(function () {
  "use strict";
  var dialog = document.getElementById("site-search");
  if (!dialog) return;
  var input = document.getElementById("site-search-q");
  var results = document.getElementById("site-search-results");
  var index = null;

  function load() {
    if (index) return Promise.resolve(index);
    return fetch("/blog/search.json", { headers: { Accept: "application/json" } })
      .then(function (r) { return r.json(); }).then(function (d) { index = d; return d; });
  }
  function open() {
    if (dialog.open) return;
    dialog.showModal();
    input.focus();
    load().then(draw);
  }
  function close() { dialog.close(); }

  function words(q) { return q.toLowerCase().split(/\s+/).filter(Boolean); }
  function hits(text, ws) {
    text = (text || "").toLowerCase();
    return ws.every(function (w) { return text.indexOf(w) !== -1; });
  }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    return e;
  }
  function group(label, items, render) {
    if (!items.length) return null;
    var g = el("section", "site-search__group");
    g.appendChild(el("h3", null, label));
    items.forEach(function (i) { g.appendChild(render(i)); });
    return g;
  }
  function draw() {
    if (!index) return;
    var q = input.value.trim();
    var ws = words(q);
    results.textContent = "";
    if (!ws.length) {
      var latest = group("Latest posts", index.posts.slice(0, 5), post);
      if (latest) results.appendChild(latest);
      return;
    }
    var posts = index.posts.filter(function (p) { return hits(p.title + " " + p.excerpt + " " + p.tags.join(" "), ws); })
      .sort(function (a, b) { return hits(b.title, ws) - hits(a.title, ws); }).slice(0, 12);
    var authors = index.authors.filter(function (a) { return hits(a.name, ws); });
    var tags = index.tags.filter(function (t) { return hits(t.name, ws); });
    [group("Authors", authors, link), group("Tags", tags, link), group("Posts", posts, post)].forEach(function (g) {
      if (g) results.appendChild(g);
    });
    if (!results.children.length) results.appendChild(el("p", "site-search__none", "No matches for “" + q + "”."));
  }
  function post(p) {
    var a = el("a", "site-search__post");
    a.href = p.url;
    a.appendChild(el("strong", null, p.title));
    if (p.excerpt) a.appendChild(el("span", null, p.excerpt));
    return a;
  }
  function link(i) {
    var a = el("a", "site-search__link", i.name);
    a.href = i.url;
    return a;
  }

  input.addEventListener("input", draw);
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter") {
      var first = results.querySelector("a");
      if (first) { e.preventDefault(); location.href = first.href; }
    }
  });
  document.querySelectorAll("[data-search-open]").forEach(function (b) { b.addEventListener("click", open); });
  dialog.querySelector("[data-search-close]").addEventListener("click", close);
  dialog.addEventListener("click", function (e) { if (e.target === dialog) close(); });
  document.addEventListener("keydown", function (e) {
    var typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName) || document.activeElement.isContentEditable;
    if ((e.key === "k" && (e.metaKey || e.ctrlKey)) || (e.key === "/" && !typing)) {
      e.preventDefault();
      open();
    }
  });
})();
