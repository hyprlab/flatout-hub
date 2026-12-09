/* The site's search: the button in the header, or / or Ctrl/Cmd+K, opens a
   field and nothing else; typing looks through /search.json (the projects,
   every published post, the tags and authors) in the browser. Up and Down
   move through what it finds, Enter opens the first or the chosen one. */
(function () {
  "use strict";
  var dialog = document.getElementById("site-search");
  if (!dialog) return;
  var input = document.getElementById("site-search-q");
  var results = document.getElementById("site-search-results");
  var index = null;

  function load() {
    if (index) return Promise.resolve(index);
    return fetch("/search.json", { headers: { Accept: "application/json" } })
      .then(function (r) {
        if (!r.ok) throw new Error("search " + r.status);
        return r.json();
      }).then(function (d) { index = d; return d; });
  }
  function open() {
    if (dialog.open) return;
    input.value = "";
    results.textContent = "";
    dialog.showModal();
    input.focus();
    load().then(draw, function () {
      results.textContent = "";
      results.appendChild(el("p", "site-search__none", "The search isn't available right now."));
    });
  }
  function close() { dialog.close(); }

  function words(q) { return q.toLowerCase().split(/\s+/).filter(Boolean); }
  function hits(text, ws) {
    text = (text || "").toLowerCase();
    return ws.every(function (w) { return text.indexOf(w) !== -1; });
  }
  // What matches, with a match in the name ahead of one in the rest.
  function find(list, ws, name, rest) {
    return list.filter(function (x) { return hits(name(x) + " " + rest(x), ws); })
      .sort(function (a, b) { return hits(name(b), ws) - hits(name(a), ws); });
  }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    return e;
  }
  function picture(cls, src) {
    var img = el("img", cls);
    img.alt = "";
    img.loading = "lazy";
    img.src = src;
    return img;
  }
  function hit(url, lead, title, text, date) {
    var a = el("a", "site-search__hit");
    a.href = url;
    if (lead) a.appendChild(lead);
    var w = el("span", "site-search__words");
    w.appendChild(el("strong", null, title));
    if (text) w.appendChild(el("span", null, text));
    if (date) w.appendChild(el("time", null, date));
    a.appendChild(w);
    return a;
  }
  function app(p) {
    var icon;
    if (p.icon) {
      icon = picture("site-search__app" + (p.round ? " p-round" : ""), p.icon);
    } else {
      icon = el("span", "site-search__app site-search__app--letter", p.name.slice(0, 1).toUpperCase());
      icon.style.background = p.color;
      icon.style.color = p.ink;
    }
    var a = hit(p.url, icon, p.name, p.text);
    if (p.external) { a.target = "_blank"; a.rel = "noopener"; }
    return a;
  }
  function post(p) {
    return hit(p.url, p.image ? picture("site-search__photo", p.image) : el("span", "site-search__photo"),
               p.title, p.excerpt, p.date);
  }
  function link(i) { return hit(i.url, null, i.name); }

  function draw() {
    if (!index) return;
    var q = input.value.trim(), ws = words(q);
    results.textContent = "";
    if (!ws.length) return;
    var none = function () { return ""; }, name = function (x) { return x.name; };
    [["Apps", find(index.projects, ws, name, function (p) { return p.text + " " + p.topics.join(" "); }), app],
     ["Posts", find(index.posts, ws, function (p) { return p.title; },
                    function (p) { return p.excerpt + " " + p.tags.join(" "); }).slice(0, 12), post],
     ["Tags", find(index.tags, ws, name, none), link],
     ["Authors", find(index.authors, ws, name, none), link]
    ].forEach(function (g) {
      if (!g[1].length) return;
      var box = el("section", "site-search__group");
      box.appendChild(el("h3", null, g[0]));
      g[1].forEach(function (x) { box.appendChild(g[2](x)); });
      results.appendChild(box);
    });
    results.scrollTop = 0;
    if (!results.children.length) results.appendChild(el("p", "site-search__none", "No matches for “" + q + "”."));
  }

  input.addEventListener("input", draw);
  dialog.addEventListener("keydown", function (e) {
    var all = Array.prototype.slice.call(results.querySelectorAll("a"));
    var at = all.indexOf(document.activeElement);
    if (e.key === "Enter" && document.activeElement === input && all[0]) {
      e.preventDefault();
      all[0].click();
    } else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && all.length) {
      e.preventDefault();
      var next = at + (e.key === "ArrowDown" ? 1 : -1);
      (next < 0 ? input : all[Math.min(next, all.length - 1)]).focus();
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
