/* The Hub's motion, on top of site.js: the light and the tilt that follow
 * the pointer across a project's surface, the parallax of the art inside it
 * as the page scrolls, and the icons around the hero leaning away from the
 * pointer. All of it writes CSS variables (surfaces.css draws them), once
 * per frame at most, and none of it runs for visitors who ask for less
 * motion or on touch screens, where there is no pointer to follow.
 */
(function () {
  "use strict";

  var site = window.FlatoutSite;
  if (!site) return;
  var still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var fine = window.matchMedia("(hover: hover) and (pointer: fine)").matches;
  if (still) return;

  function frame(fn) {
    var queued = false;
    return function () {
      var args = arguments;
      if (queued) return;
      queued = true;
      requestAnimationFrame(function () { queued = false; fn.apply(null, args); });
    };
  }

  /* ————— A surface under the pointer ————— */
  // The light sits under the pointer; the surface tilts toward it, no more
  // than a few degrees, and settles back when the pointer leaves.
  site.on("[data-surface]", function (el) {
    if (!fine) return;
    var MAX = 3.2;
    var move = frame(function (x, y) {
      var r = el.getBoundingClientRect();
      var px = (x - r.left) / r.width, py = (y - r.top) / r.height;
      el.style.setProperty("--mx", (px * 100).toFixed(1) + "%");
      el.style.setProperty("--my", (py * 100).toFixed(1) + "%");
      el.style.setProperty("--ry", ((px - 0.5) * 2 * MAX).toFixed(2) + "deg");
      el.style.setProperty("--rx", ((0.5 - py) * 2 * MAX * 0.7).toFixed(2) + "deg");
    });
    el.addEventListener("pointermove", function (e) { move(e.clientX, e.clientY); });
    el.addEventListener("pointerleave", function () {
      requestAnimationFrame(function () {
        el.style.setProperty("--rx", "0deg");
        el.style.setProperty("--ry", "0deg");
      });
    });
  });

  /* ————— Parallax as the page scrolls ————— */
  // --py runs from 1 while a surface enters at the bottom of the screen to
  // -1 as it leaves at the top; the art inside moves against the scroll.
  var surfaces = [];
  var visible = new Set();
  var update = frame(function () {
    var h = window.innerHeight;
    visible.forEach(function (el) {
      var r = el.getBoundingClientRect();
      var t = ((r.top + r.height / 2) - h / 2) / (h / 2 + r.height / 2);
      el.style.setProperty("--py", Math.max(-1, Math.min(1, t)).toFixed(3));
    });
  });
  var watcher = "IntersectionObserver" in window ? new IntersectionObserver(function (entries) {
    entries.forEach(function (e) { if (e.isIntersecting) visible.add(e.target); else visible.delete(e.target); });
    update();
  }) : null;
  site.on("[data-surface]", function (el) {
    if (!watcher || surfaces.indexOf(el) !== -1) return;
    surfaces.push(el);
    watcher.observe(el);
  });
  window.addEventListener("scroll", update, { passive: true });
  window.addEventListener("resize", update);

  /* ————— The icons around the hero ————— */
  site.on("[data-orbit]", function (orbit) {
    if (!fine) return;
    var hero = orbit.closest(".hero") || document.body;
    var move = frame(function (x, y) {
      var r = hero.getBoundingClientRect();
      orbit.style.setProperty("--ox", (((x - r.left) / r.width - 0.5) * 2).toFixed(3));
      orbit.style.setProperty("--oy", (((y - r.top) / r.height - 0.5) * 2).toFixed(3));
    });
    hero.addEventListener("pointermove", function (e) { move(e.clientX, e.clientY); });
    hero.addEventListener("pointerleave", function () {
      orbit.style.setProperty("--ox", "0");
      orbit.style.setProperty("--oy", "0");
    });
  });
})();
