/* The API and agents page: tokens, and how to connect scripts and agents.
 * No dependencies, no build step. Everything goes through the JSON API, the
 * same endpoints a token or an agent uses.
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
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    return fetch(url, opts).then(function (resp) {
      return resp.json().catch(function () { return {}; }).then(function (data) {
        if (!resp.ok) { var e = new Error(data.error || "Something went wrong."); e.status = resp.status; throw e; }
        return data;
      });
    }, function () { throw new Error("Can't reach the server."); });
  }
  function when(iso) {
    if (!iso) return "";
    try { return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }); }
    catch (_) { return iso; }
  }
  function showError(id, err) {
    var box = document.getElementById(id);
    box.textContent = err ? err.message : "";
    box.hidden = !err;
  }
  function copy(text) {
    if (navigator.clipboard) return navigator.clipboard.writeText(text).then(function () { F.toast("Copied"); });
    prompt("Copy this:", text);
    return Promise.resolve();
  }
  var STATUS = {
    queued: "Waiting", processing: "Publishing", live: "Live", superseded: "Earlier",
    failed: "Failed", ended: "Ended", withdrawn: "Withdrawn", pruned: "Pruned"
  };

  // Live builds of another app than the site's: the site, its install files
  // and the channel tiles leave them out, so say so and say how to fix it.
  // On the App page itself the fix is the form underneath.
  function showMismatch(repoInfo, onAppPage) {
    var box = document.getElementById("app-id-mismatch");
    if (!box) return;
    box.innerHTML = "";
    var ids = repoInfo.unmatched_app_ids || [];
    box.hidden = !ids.length;
    if (!ids.length) return;
    // Builds only the beta channel has are a separate beta app: the beta
    // app ID is the setting that fixes them, not the app ID.
    var betaIds = repoInfo.unmatched_beta_app_ids || [];
    var betaOnly = ids.every(function (id) { return betaIds.indexOf(id) !== -1; });
    var field = betaOnly ? "beta app ID" : "app ID";
    var current = betaOnly ? repoInfo.beta_app_id : repoInfo.app_id;
    box.appendChild(el("p", {}, [
      el("strong", { text: "The site doesn't show these releases. " }),
      "They are for " + ids.join(", ") + ", but the site's " + field + " is " + current + ". " +
      "The homepage, the install files and the channel tiles only show releases of the site's app."
    ]));
    box.appendChild(el("p", {}, onAppPage
      ? ["Set the " + field + " below to " + ids[0] + ", or upload a bundle for " + current + "."]
      : [el("a", { class: "link", href: "/admin/app", text: "Set the " + field + " under Repository > App" }),
         ", or upload a bundle for " + current + "."]));
  }

  /* ————— API and agents ————— */
  var apiPage = document.getElementById("api-page");
  if (apiPage) {
    var list = document.getElementById("token-list");
    var loadTokens = function () {
      call("GET", "/api/v1/tokens").then(function (data) {
        list.innerHTML = "";
        if (!data.tokens.length) list.appendChild(el("li", { class: "hint", text: "No tokens yet." }));
        data.tokens.forEach(function (t) {
          var meta = [t.prefix + "…", "can " + t.scopes.join(", "), "by " + t.owner,
                      t.last_used_at ? "used " + when(t.last_used_at) : "never used",
                      t.expires_at ? "expires " + when(t.expires_at) : ""].filter(Boolean).join(" · ");
          list.appendChild(el("li", { class: "manage-item" }, [
            el("div", { class: "manage-meta" }, [el("span", { class: "manage-title", text: t.name }), el("span", { class: "manage-sub", text: meta })]),
            el("button", { type: "button", class: "btn btn--danger btn--xs", text: "Revoke", onclick: function () {
              if (!confirm('Revoke "' + t.name + '"? Anything using it stops working at once.')) return;
              call("DELETE", "/api/v1/tokens/" + t.id).then(function () { F.toast("Revoked " + t.name); loadTokens(); }).catch(F.toastError);
            } })
          ]));
        });
      }).catch(F.toastError);
    };
    document.getElementById("token-form").addEventListener("submit", function (e) {
      e.preventDefault();
      showError("token-error", null);
      var scopes = Array.prototype.map.call(document.querySelectorAll('input[name="scope"]:checked'), function (c) { return c.value; });
      var days = document.getElementById("token-days").value;
      call("POST", "/api/v1/tokens", { name: document.getElementById("token-name").value, scopes: scopes, expires_in_days: days ? parseInt(days, 10) : null })
        .then(function (data) {
          document.getElementById("token-value").textContent = data.token;
          document.getElementById("token-new").hidden = false;
          document.getElementById("token-form").reset();
          loadTokens();
        }).catch(function (err) { showError("token-error", err); });
    });
    document.getElementById("token-copy").addEventListener("click", function () {
      copy(document.getElementById("token-value").textContent);
    });
    loadTokens();
  }
})();
