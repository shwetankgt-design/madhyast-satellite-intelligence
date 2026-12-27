/* Shared client: auth, API calls, formatting, small UI helpers. Used by the console and the field app. */
(function () {
  "use strict";
  var KEY = "madhyast.session";

  function store(k, v) {
    try {
      if (v === undefined) return JSON.parse(localStorage.getItem(k) || "null");
      if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, JSON.stringify(v));
    } catch (e) { return null; }
  }

  var session = store(KEY);
  // Sessions saved before the server sent its permission list: sign in again so the menu matches the server.
  if (session && !(session.user && session.user.permissions && session.user.screens)) { session = null; store(KEY, null); }
  // Native app (Capacitor): pages are served from the phone, the API lives on a server the user configures.
  var IS_APP = !!(window.Capacitor && window.Capacitor.isNativePlatform && window.Capacitor.isNativePlatform());
  function base() { return IS_APP ? (store("madhyast.server") || "") : ""; }
  function url(path) { return path && path.charAt(0) === "/" ? base() + path : path; }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function toast(msg, isErr) {
    var box = document.querySelector(".toast");
    if (!box) { box = document.createElement("div"); box.className = "toast"; document.body.appendChild(box); }
    var d = document.createElement("div");
    if (isErr) d.className = "err";
    d.textContent = msg;
    box.appendChild(d);
    setTimeout(function () { d.remove(); }, isErr ? 7000 : 3500);
  }

  function problemText(body, status) {
    if (!body) return "Request failed (" + status + ")";
    var t = body.title || body.detail || ("Request failed (" + status + ")");
    var d = body.detail;
    if (Array.isArray(d) && d.length) {
      t += ": " + d.slice(0, 3).map(function (x) {
        return typeof x === "string" ? x : ((x.loc ? x.loc.join(".") + " " : "") + (x.msg || JSON.stringify(x)));
      }).join("; ");
    }
    return t;
  }

  async function api(method, path, body, opts) {
    opts = opts || {};
    var headers = { "Content-Type": "application/json" };
    if (session && session.token) headers.Authorization = "Bearer " + session.token;
    var uat = store("madhyast.uatcode");
    if (uat) headers["X-UAT-Code"] = uat;
    var res;
    try {
      if (IS_APP && !base()) throw new Error("Set the server address first");
      res = await fetch(base() + "/v1" + path, { method: method, headers: headers, body: body === undefined ? undefined : JSON.stringify(body) });
    } catch (e) {
      if (!opts.quiet) toast("Cannot reach the server. Is it running?", true);
      throw e;
    }
    if (res.status === 401) { logout(); throw new Error("signed out"); }
    if (res.status === 204) return null;
    var data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (!res.ok) {
      var err = new Error(problemText(data, res.status));
      err.status = res.status; err.body = data;
      if (!opts.quiet) toast(err.message, true);
      throw err;
    }
    return data;
  }

  function logout() { session = null; store(KEY, null); location.reload(); }

  function can(perm) {
    // The server sends the permission list at sign-in (security.ROLE_PERMISSIONS), so this never drifts from it.
    var perms = session && session.user && session.user.permissions;
    return !!perms && (perms.indexOf("*") >= 0 || perms.indexOf(perm) >= 0);
  }

  // Console tabs this user may open (server list, security.ROLE_SCREENS).
  function screens() { return (session && session.user && session.user.screens) || []; }
  function canScreen(id) { var s = screens(); return s.indexOf("*") >= 0 || s.indexOf(id) >= 0; }

  // Sign-in landing page: brand story on the left, sign-in on the right (stacked on phones).
  function loginShell(title, subtitle, body) {
    return '<div class="login"><section class="login-hero">' +
      // drop the official file in as assets/dgtl-logo.svg (or .png); until then the text mark shows
      '<div class="dgtl"><img src="assets/dgtl-logo.svg" alt="DGTL" onload="this.nextSibling.hidden=true" onerror="if(/svg$/.test(this.src))this.src=\'assets/dgtl-logo.png\';else this.remove()"><span>DGTL</span></div>' +
      '<div class="login-story"><h1>See every farm from space.</h1><p>Satellite crop intelligence that turns each new image into clear work for the field team.</p>' +
      '<ul><li><b>Watch</b> crop health on 10 m squares of every plot</li><li><b>Decide</b> with rules your agronomists approve</li><li><b>Act</b> through field officers, with photo proof</li></ul></div>' +
      '<div class="login-foot">Sentinel-1 and Sentinel-2 imagery</div></section>' +
      '<main class="login-main"><div class="login-form"><div><h2>' + esc(title) + '</h2><p class="muted">' + esc(subtitle) + "</p></div>" + body + "</div></main></div>";
  }

  async function renderLogin(root, title, subtitle) {
    var users = [], err = null;
    var needCode = false;
    try { users = await api("GET", "/auth/dev-users", undefined, { quiet: true }); } catch (e) { users = []; err = e.message; needCode = e.status === 403; }
    if (needCode) {
      root.innerHTML = loginShell(title, subtitle, '<div class="note">This UAT site needs an access code. Ask the project team for it.</div>' +
        '<form id="uat-f" class="stack"><label class="field"><span>Access code</span><input id="uat-c" type="password" autocomplete="off" required></label>' +
        '<button class="btn primary login-go" type="submit">Continue</button>' + (store("madhyast.uatcode") ? '<div class="note crit small">That code was not accepted.</div>' : "") + "</form>");
      root.querySelector("#uat-f").onsubmit = function (ev) { ev.preventDefault(); store("madhyast.uatcode", root.querySelector("#uat-c").value.trim()); location.reload(); };
      return;
    }
    var roleText = { agronomist: "Agronomy lead", fpo_manager: "FPO / society manager", admin: "Administrator", rule_author: "Rule author", rule_approver: "Rule approver", analyst: "Analyst",
      field_officer: "Field officer (LRP)", data_manager: "Data manager", viewer: "Viewer" };
    function roles(u) { return u.roles.map(function (r) { return roleText[r] || r; }).join(", "); }
    root.innerHTML = loginShell(title, subtitle,
      (IS_APP ? '<div class="card stack" style="padding:12px"><label class="field"><span>Server address</span><input id="srv" inputmode="url" placeholder="http://192.168.1.20:8080" value="' + esc(base()) + '"><small>The computer running scripts/run-local.sh (same Wi-Fi), or your production URL.</small></label>' +
        '<button class="btn" id="srv-save">Save and connect</button>' + (err && base() ? '<div class="note crit small">Cannot reach ' + esc(base()) + ": " + esc(err) + "</div>" : "") + "</div>" : "") +
      (users.length ? '<form id="login-f" class="stack"><label class="field"><span>Login name</span><select id="login-u" required><option value="">Choose your name</option>' +
        users.map(function (u) { return '<option value="' + esc(u.subject) + '">' + esc((u.name || u.subject) + " — " + roles(u)) + "</option>"; }).join("") + "</select></label>" +
        '<div class="small muted" id="login-who" aria-live="polite"></div><button class="btn primary login-go" type="submit">Sign in</button></form>' +
        '<p class="small muted">UAT sign-in with test users. Production signs in through your identity provider (OIDC).</p>'
        : (IS_APP && !base() ? '<div class="note"><span>Enter the server address above to sign in.</span></div>' :
          '<div class="note crit"><span>No users found. Check the server is running (<span class="mono">scripts/run-local.sh</span>)' + (err ? ": " + esc(err) : "") + ".</span></div>")));
    var sv = root.querySelector("#srv-save");
    if (sv) sv.onclick = function () { store("madhyast.server", root.querySelector("#srv").value.trim().replace(/\/+$/, "")); location.reload(); };
    var f = root.querySelector("#login-f");
    if (!f) return;
    var sel = f.querySelector("#login-u"), last = store("madhyast.lastuser");
    function who() {
      var u = users.filter(function (x) { return x.subject === sel.value; })[0], t = (u && u.territory) || {};
      f.querySelector("#login-who").textContent = u ? "Signs in as " + u.subject + ((t.areas || []).length ? " · " + t.areas.join(", ") : "") : "";
    }
    if (users.some(function (u) { return u.subject === last; })) sel.value = last;
    sel.onchange = who; who();
    f.onsubmit = async function (ev) {
      ev.preventDefault();
      var go = f.querySelector(".login-go"); go.disabled = true;
      try {
        var r = await api("POST", "/auth/dev-login", { subject: sel.value });
        store("madhyast.lastuser", sel.value); session = { token: r.token, user: r.user }; store(KEY, session); location.reload();
      } catch (e) { go.disabled = false; }
    };
  }

  function fmtDate(v) {
    if (!v) return "—";
    var d = new Date(v.length === 10 ? v + "T00:00:00" : v);
    return isNaN(d) ? esc(v) : d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
  }
  function fmtTime(v) {
    if (!v) return "—";
    var d = new Date(v);
    return isNaN(d) ? esc(v) : d.toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  }
  function fmtNum(v, dp) { return v == null ? "—" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: dp == null ? 0 : dp }); }

  function modal(html, onMount) {
    var bg = document.createElement("div");
    bg.className = "modal-bg";
    bg.innerHTML = '<div class="modal" role="dialog" aria-modal="true">' + html + "</div>";
    document.body.appendChild(bg);
    function close() { bg.remove(); document.removeEventListener("keydown", onKey); }
    function onKey(e) { if (e.key === "Escape") close(); }
    document.addEventListener("keydown", onKey);
    bg.addEventListener("click", function (e) { if (e.target === bg) close(); });
    bg.querySelectorAll("[data-close]").forEach(function (b) { b.onclick = close; });
    if (onMount) onMount(bg.querySelector(".modal"), close);
    return close;
  }

  // Download rows as CSV; text starting with = + - @ is quoted so a spreadsheet does not run it as a formula.
  function csv(name, rows) {
    var cols = Object.keys(rows[0]), cell = function (v) { var t = v == null ? "" : String(v); if (/^[=+\-@]/.test(t) && isNaN(t)) t = "'" + t; return '"' + t.replace(/"/g, '""') + '"'; };
    var a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob(["\ufeff" + [cols.join(",")].concat(rows.map(function (r) { return cols.map(function (c) { return cell(r[c]); }).join(","); })).join("\n")], { type: "text/csv" }));
    a.download = name; a.click(); URL.revokeObjectURL(a.href);
  }

  window.M = { csv: csv, isApp: IS_APP, url: url, base: base, api: api, esc: esc, toast: toast, store: store, logout: logout, can: can, canScreen: canScreen, screens: screens, renderLogin: renderLogin,
    fmtDate: fmtDate, fmtTime: fmtTime, fmtNum: fmtNum, modal: modal, get session() { return session; } };
})();
