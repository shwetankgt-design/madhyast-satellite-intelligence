/* Madhyast Satellite Intelligence: web console. Hash routes, one view function per screen. */
(function () {
  "use strict";
  var api = M.api, esc = M.esc, fd = M.fmtDate, ft = M.fmtTime, fn = M.fmtNum;
  var root = document.getElementById("root");
  var charts = [], maps = [];
  var state = { programme: M.store("madhyast.programme") || null, programmes: [] };

  var ICON = {
    dash: '<path d="M3 13h8V3H3zM13 21h8V11h-8zM3 21h8v-6H3zM13 3v6h8V3z"/>',
    map: '<path d="M9 18l-6 3V6l6-3 6 3 6-3v15l-6 3-6-3zM9 3v15M15 6v15"/>',
    farm: '<path d="M3 21h18M5 21V10l7-5 7 5v11M9 21v-6h6v6"/>',
    alert: '<path d="M12 3l10 18H2zM12 10v5M12 18h.01"/>',
    rules: '<path d="M4 6h16M4 12h10M4 18h7M17 15l2 2 4-4"/>',
    config: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
    ops: '<path d="M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01"/>',
    supply: '<path d="M3 20h18M6 16v-5M11 16V7M16 16v-7M20 5l-4 4-5-4-6 4"/>',
    field: '<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>',
  };
  function icon(n) { return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + ICON[n] + "</svg>"; }

  // Navigation mirrors the Satellite Intelligence design: Today · Know the land · Monitor · Act · Govern.
  var VIEWS = {};  // filled below and by sat-views.js (MC.register)
  var ROUTES = [
    { id: "today", label: "Today", icon: "dash", sec: "" },
    { id: "coverage", label: "Coverage & enrolment", icon: "map", sec: "Know the land" },
    { id: "farmers", label: "Farmers & plots", icon: "farm", sec: "Know the land" },
    { id: "registry", label: "Farm registry", icon: "farm", sec: "Know the land" },
    { id: "exceptions", label: "Exception dashboard", icon: "alert", sec: "Monitor" },
    { id: "command", label: "Command centre", icon: "dash", sec: "Monitor" },
    { id: "plot", label: "Plot intelligence", icon: "map", sec: "Monitor" },
    { id: "pipeline", label: "Imagery pipeline", icon: "ops", sec: "Monitor", perm: "scenes:read" },
    { id: "datapull", label: "Pull satellite data", icon: "ops", sec: "Monitor", perm: "pipeline:run" },
    { id: "outlook", label: "Production outlook", icon: "supply", sec: "Buy" },
    { id: "workflow", label: "Workflow board", icon: "rules", sec: "Act" },
    { id: "field-preview", label: "Field & farmer app", icon: "field", sec: "Act" },
    { id: "rules", label: "Rule engine", icon: "rules", sec: "Govern", perm: "rules:read" },
    { id: "calibration", label: "Rule calibration", icon: "rules", sec: "Govern", perm: "calibration:read" },
    { id: "config", label: "Regions & crops", icon: "config", sec: "Govern", perm: "config:read" },
    { id: "requirements", label: "Requirements", icon: "ops", sec: "Govern" },
  ];
  var ALIASES = { dashboard: "today", map: "command", farms: "farmers", alerts: "workflow", ops: "pipeline" };
  var HOME_URL = "https://madhyast-demo-277675871567.asia-south1.run.app/";

  // ------------------------------------------------------------------ helpers

  function pill(text, kind) { return '<span class="pill ' + (kind || "") + '">' + esc(text) + "</span>"; }
  var STATUS_KIND = { new: "info", in_review: "warn", approved: "info", in_field: "warn", verified: "good", closed: "good",
    rejected: "", cleared: "good", expired: "", draft: "", live: "good", retired: "", Healthy: "good", Monitor: "warn",
    Act: "crit", None: "", usable: "good", partial: "warn", cloudy: "",
    queued: "info", running: "warn", succeeded: "good", failed: "crit", dead: "crit", processed: "good", skipped: "",
    discovered: "info", processing: "warn", searching: "warn", completed: "good", cancelled: "", fresh: "good", aging: "warn", stale: "crit", never: "crit", no_farms: "", valid: "good", rejected_b: "crit", missing: "", polygon: "good", pin: "info", none: "" };
  function statusPill(s) { return pill(String(s).replace(/_/g, " "), STATUS_KIND[s] || ""); }
  function prioPill(p) { return pill(p, { high: "crit", medium: "warn", low: "" }[p]); }
  function tierPill(t) { return pill({ polygon: "Walked boundary", pin: "GPS pin", none: "Not monitored" }[t] || t, STATUS_KIND[t]); }
  function boundaryPill(b) { return pill(b, { valid: "good", rejected: "crit", missing: "" }[b]); }
  function adminText(path) { return (path || []).map(function (a) { return a.name; }).join(" › ") || "—"; }
  function qs(o) { var p = Object.keys(o).filter(function (k) { return o[k] !== "" && o[k] != null; }).map(function (k) {
    return Array.isArray(o[k]) ? o[k].map(function (v) { return encodeURIComponent(k) + "=" + encodeURIComponent(v); }).join("&") : encodeURIComponent(k) + "=" + encodeURIComponent(o[k]); });
    return p.length ? "?" + p.join("&") : ""; }
  function kpi(label, value, unit, mean) {
    return '<div class="card kpi"><div class="label">' + esc(label) + '</div><div><span class="v">' + value + '</span>' +
      (unit ? '<span class="u">' + esc(unit) + "</span>" : "") + "</div>" + (mean ? '<div class="mean">' + mean + "</div>" : "") + "</div>";
  }
  function head(title, q, actions) {
    return '<div class="page-head"><div><h1>' + esc(title) + "</h1>" + (q ? '<p class="q">' + q + "</p>" : "") + "</div>" +
      (actions ? '<div class="actions">' + actions + "</div>" : "") + "</div>";
  }
  function table(cols, rows, onClickAttr) {
    if (!rows.length) return '<div class="empty">Nothing to show.</div>';
    return '<div class="tablewrap"><table><thead><tr>' + cols.map(function (c) { return "<th" + (c.num ? ' class="num"' : "") + ">" + esc(c.h) + "</th>"; }).join("") +
      "</tr></thead><tbody>" + rows.map(function (r) {
        return "<tr" + (onClickAttr ? ' class="click" ' + onClickAttr(r) : "") + ">" + cols.map(function (c) { return "<td" + (c.num ? ' class="num"' : "") + ">" + c.v(r) + "</td>"; }).join("") + "</tr>";
      }).join("") + "</tbody></table></div>";
  }
  function bindRowLinks(el) { el.querySelectorAll("tr[data-go]").forEach(function (tr) { tr.onclick = function () { location.hash = tr.dataset.go; }; }); }
  function cleanup() { charts.forEach(function (c) { c.destroy(); }); charts = []; maps.forEach(function (m) { m.remove(); }); maps = []; }
  function cssVar(n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); }

  function baseLayers() {
    var osm = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap contributors" });
    var sat = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      { maxZoom: 19, attribution: "Imagery © Esri, Maxar, Earthstar Geographics" });
    return { "Satellite": sat, "Streets": osm };
  }
  function newMap(el, center, zoom) {
    var layers = baseLayers();
    var m = L.map(el, { center: center || [14.0, 75.3], zoom: zoom || 9, layers: [layers.Satellite] });
    L.control.layers(layers).addTo(m);
    L.control.scale({ imperial: false }).addTo(m);
    maps.push(m);
    return m;
  }

  // ------------------------------------------------------------------ shell

  function shell() {
    var u = M.session.user;
    var partnerOnly = u.roles.length === 1 && u.roles[0] === "partner";  // team share link: no other apps
    var lastSec = null;
    root.innerHTML = '<div class="shell"><aside class="side" id="side"><div class="brand"><div class="brand-mark">M</div><div><b>Madhyast</b><span>Satellite Intelligence</span></div></div>' +
      ROUTES.filter(function (r) { return M.canScreen(r.id) && (!r.perm || M.can(r.perm)); }).map(function (r) {
        var sec = r.sec !== lastSec && r.sec ? '<div class="nav-sec">' + esc(r.sec) + "</div>" : "";
        lastSec = r.sec;
        return sec + '<a class="nav" href="#/' + r.id + '" data-r="' + r.id + '">' + icon(r.icon) + esc(r.label) + "</a>";
      }).join("") +
      (partnerOnly ? "" : '<div class="nav-sec">Field</div><a class="nav" href="/field" target="_blank" rel="noopener">' + icon("field") + "Field app (LRP)</a>" +
      '<a class="nav" href="' + HOME_URL + '" target="_blank" rel="noopener" title="Madhyast home">' + icon("farm") + "Madhyast home</a>") +
      '<div class="side-foot"><div><b>' + esc(u.name || u.subject) + '</b></div><div style="opacity:.7">' + esc(u.roles.join(", ")) + '</div>' +
      '<button class="nav" id="logout" style="padding:6px 0;margin-top:6px">Sign out</button></div></aside>' +
      '<div class="main"><header class="top"><button class="btn ghost burger" id="burger" aria-label="Menu">☰</button><span class="crumb" id="crumb"></span><span class="grow"></span>' +
      '<div style="position:relative"><input id="gsearch" placeholder="Search farmer, village, item…" style="width:240px;min-height:32px" autocomplete="off"><div id="gsearch-res" class="card" style="position:absolute;right:0;top:38px;width:340px;display:none;z-index:900;padding:8px"></div></div>' +
      '<label class="small muted" for="prog">Programme</label><select id="prog" style="width:auto;min-width:200px"></select>' +
      '<button class="btn ghost sm" id="theme" title="Toggle theme" aria-label="Toggle theme">◐</button></header><main class="content" id="view"></main></div></div>';
    document.getElementById("logout").onclick = M.logout;
    document.getElementById("burger").onclick = function () { document.getElementById("side").classList.toggle("open"); };
    document.getElementById("theme").onclick = function () {
      var cur = document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
      document.documentElement.dataset.theme = cur === "dark" ? "light" : "dark";
      M.store("madhyast.theme", document.documentElement.dataset.theme); route();
    };
    var sel = document.getElementById("prog");
    sel.innerHTML = '<option value="">All programmes</option>' + state.programmes.map(function (p) {
      return '<option value="' + esc(p.code) + '">' + esc(p.name) + "</option>"; }).join("");
    sel.value = state.programme || "";
    sel.onchange = function () { state.programme = sel.value || null; M.store("madhyast.programme", state.programme); route(); };
    var gs = document.getElementById("gsearch"), gr = document.getElementById("gsearch-res"), gt;
    gs.oninput = function () {
      clearTimeout(gt);
      if (gs.value.trim().length < 2) { gr.style.display = "none"; return; }
      gt = setTimeout(async function () {
        var r = await api("GET", "/search?q=" + encodeURIComponent(gs.value.trim()), undefined, { quiet: true });
        gr.innerHTML = (r.farms.map(function (f) { return '<a class="user-btn" style="margin-bottom:4px" href="#/plot/' + f.id + '"><span><b>' + esc(f.farmer) + '</b><br><span class="small muted">' + esc(f.external_id + " · " + f.place) + "</span></span></a>"; }).join("") +
          r.areas.map(function (a) { return '<a class="user-btn" style="margin-bottom:4px" href="#/farmers?area=' + encodeURIComponent(a) + '"><span>Village / area <b>' + esc(a) + "</b></span></a>"; }).join("") +
          r.items.map(function (i) { return '<a class="user-btn" style="margin-bottom:4px" href="#/alert/' + i.id + '"><span>#' + i.id + " " + esc(i.title) + "</span>" + statusPill(i.status) + "</a>"; }).join("")) || '<div class="small muted">No match</div>';
        gr.style.display = "block";
        gr.querySelectorAll("a").forEach(function (a) { a.onclick = function () { gr.style.display = "none"; gs.value = ""; }; });
      }, 250);
    };
    gs.onblur = function () { setTimeout(function () { gr.style.display = "none"; }, 200); };
  }

  async function route() {
    cleanup();
    var hash = location.hash.replace(/^#\/?/, "").split("?")[0] || "today";
    var parts = hash.split("/");
    if (ALIASES[parts[0]]) parts[0] = ALIASES[parts[0]];
    if (parts[0] === "farm") parts[0] = "plot";
    var view = document.getElementById("view");
    document.getElementById("side").classList.remove("open");
    var navId = parts[0] === "alert" ? "workflow" : parts[0] === "ruleset" ? "rules" : parts[0];
    // Each user opens only their own tabs, also when typing the address by hand.
    var allowed = ROUTES.filter(function (x) { return M.canScreen(x.id) && (!x.perm || M.can(x.perm)); });
    if (!allowed.some(function (x) { return x.id === navId; })) {
      var first = allowed[0];
      if (first && location.hash.replace(/^#\/?/, "") !== first.id) { location.hash = "#/" + first.id; return; }
      view.innerHTML = '<div class="note crit">Your role has no tabs in the web console. Ask an administrator.</div>';
      return;
    }
    document.querySelectorAll(".nav[data-r]").forEach(function (a) { a.classList.toggle("on", a.dataset.r === navId); });
    view.innerHTML = '<div class="empty">Loading…</div>';
    try {
      var r = ROUTES.filter(function (x) { return x.id === navId; })[0] || ROUTES[0];
      document.getElementById("crumb").textContent = r.label;
      if (parts[0] === "ruleset") await viewRuleSet(view, parts[1]);
      else if (parts[0] === "alert") await VIEWS.item(view, parts[1]);
      else await VIEWS[r.id](view, parts[1]);
    } catch (e) {
      view.innerHTML = '<div class="note crit">' + esc(e.message || e) + "</div>";
    }
    window.scrollTo(0, 0);
  }

  // ------------------------------------------------------------------ dashboard

  async function viewDashboard(v) {
    var d = await api("GET", "/dashboard" + qs({ programme: state.programme }));
    var maxRule = Math.max.apply(null, [1].concat(d.alerts_by_rule.map(function (r) { return r.n; })));
    var gps = {}; d.by_gps_quality.forEach(function (r) { gps[r.gps_quality] = r.n; });
    var bnd = {}; d.by_boundary.forEach(function (r) { bnd[r.boundary_status] = r.n; });
    var funnel = [["Registered farms", d.farms], ["Trusted GPS point", gps.ok || 0], ["Valid walked boundary", bnd.valid || 0],
      ["Monitored by satellite", d.monitored], ["Clear image in last 20 days", d.clear_image_20d]];
    v.innerHTML = head("What needs attention today?", "Satellite monitoring across all live programmes. Numbers update after every image and rule run.",
      '<a class="btn" href="#/map">Open farm map</a><a class="btn primary" href="#/alerts">Work the alert queue</a>') +
      '<div class="grid g4">' +
      kpi("Registered farms", fn(d.farms), "", "From the farmer survey and field app") +
      kpi("Monitored by satellite", fn(d.monitored), "farms", Math.round(100 * d.monitored / Math.max(d.farms, 1)) + "% of registered farms") +
      kpi("Open alerts", fn(d.open_alerts), "", "Assigned to LRPs or waiting for triage") +
      kpi("Last processed image", d.scenes.last_processed_image ? fd(d.scenes.last_processed_image) : "—", "", fn(d.scenes.processed) + " of " + fn(d.scenes.total) + " scenes processed") +
      "</div>" +
      '<div class="grid g-side"><div class="card"><div class="card-head"><div><h2>Open alerts by rule</h2><p>What the satellite rules are flagging right now</p></div></div>' +
      (d.alerts_by_rule.length ? '<div class="stack">' + d.alerts_by_rule.map(function (r) {
        return '<a href="#/alerts?rule=' + esc(r.rule_code) + '" style="text-decoration:none;color:inherit"><div class="row" style="justify-content:space-between"><span><span class="mono">' + esc(r.rule_code) + "</span> " + esc(r.title) +
          '</span><b>' + r.n + '</b></div><div class="bar"><i style="width:' + (100 * r.n / maxRule) + '%"></i></div></a>';
      }).join("") + "</div>" : '<div class="empty">No open alerts.</div>') + "</div>" +
      '<div class="card"><div class="card-head"><div><h2>Why only some farms are monitored</h2><p>Each step needs the one before it</p></div></div><div class="stack">' +
      funnel.map(function (f) {
        return '<div><div class="row" style="justify-content:space-between"><span>' + esc(f[0]) + "</span><b>" + fn(f[1]) + '</b></div><div class="bar"><i style="width:' + (100 * f[1] / Math.max(d.farms, 1)) + '%"></i></div></div>';
      }).join("") + '<div class="note warn small">Most survey GPS points are shared office locations. Walking each farm boundary in the field app is the fastest way to raise coverage.</div></div></div></div>' +
      '<div class="grid g2"><div class="card"><div class="card-head"><div><h2>Recent rule runs</h2><p>Each run evaluates every monitored farm in a programme</p></div></div>' +
      table([{ h: "Run", v: function (r) { return "#" + r.id; } }, { h: "Programme", v: function (r) { return esc(r.programme); } },
        { h: "Rule set", v: function (r) { return pill(r.rule_set, "brand"); } }, { h: "As of", v: function (r) { return fd(r.as_of); } },
        { h: "Farms", num: true, v: function (r) { return fn(r.farms); } }, { h: "New alerts", num: true, v: function (r) { return fn(r.new); } }], d.recent_runs) + "</div>" +
      '<div class="card"><div class="card-head"><div><h2>Open alerts by priority and status</h2></div></div><div class="grid g2"><div class="stack">' +
      d.alerts_by_priority.map(function (r) { return '<div class="row" style="justify-content:space-between">' + prioPill(r.priority) + "<b>" + r.n + "</b></div>"; }).join("") +
      '</div><div class="stack">' + d.alerts_by_status.map(function (r) { return '<div class="row" style="justify-content:space-between">' + statusPill(r.status) + "<b>" + r.n + "</b></div>"; }).join("") +
      "</div></div></div></div>";
  }

  // ------------------------------------------------------------------ map

  async function viewMap(v) {
    var regions = await api("GET", "/regions");
    v.innerHTML = head("Where are the problems?", "Monitored farms on satellite imagery. Colour shows the most serious open alert; click a farm for details.") +
      '<div class="card"><div class="filters" style="margin-bottom:10px"><label class="field"><span>Region</span><select id="m-region"><option value="">All</option>' +
      regions.map(function (r) { return '<option value="' + esc(r.code) + '">' + esc(r.name) + "</option>"; }).join("") + '</select></label>' +
      '<label class="field"><span>Show</span><select id="m-all"><option value="1">Monitored farms</option><option value="0">All farms with a location</option></select></label>' +
      '<span class="row small" style="margin-left:auto"><span class="pill crit">● Serious alert</span><span class="pill warn">● Alert</span><span class="pill good">● No alert</span><span class="pill">● Not monitored</span></span></div>' +
      '<div id="m" class="map tall"></div><div class="small muted" id="m-count" style="margin-top:6px"></div></div>';
    var m = newMap(document.getElementById("m"));
    var layer = null;
    async function load() {
      var fc = await api("GET", "/map/farms" + qs({ region: document.getElementById("m-region").value, monitored_only: document.getElementById("m-all").value === "1" }));
      if (layer) layer.remove();
      function color(p) { return p.tier === "none" ? "#9A93A6" : p.max_severity >= 3 ? cssVar("--crit") : p.open_alerts ? cssVar("--warn") : cssVar("--good"); }
      function popup(p) {
        return "<b>" + esc(p.external_id) + "</b><br>" + esc(p.farmer) + "<br>" + esc(p.crop || "") + " · " + esc(p.tier) +
          "<br>NDVI " + (p.ndvi != null ? p.ndvi + " (" + fd(p.ndvi_date) + ")" : "—") + "<br>Open alerts: " + p.open_alerts +
          '<br><a href="#/farm/' + p.id + '">Open farm →</a>';
      }
      // Farm outlines are tens of metres across: show a dot per farm when zoomed out, outlines when zoomed in.
      var shapes = L.geoJSON(fc, {
        style: function (f) { return { color: color(f.properties), weight: 2, fillOpacity: .35 }; },
        pointToLayer: function (f, ll) { return L.circleMarker(ll, { radius: 5, color: color(f.properties), fillOpacity: .8, weight: 1 }); },
        onEachFeature: function (f, l) { l.bindPopup(popup(f.properties)); },
      });
      var dots = L.layerGroup(shapes.getLayers().map(function (l) {
        var c = l.getBounds ? l.getBounds().getCenter() : l.getLatLng(), p = l.feature.properties;
        return L.circleMarker(c, { radius: 6, color: "#fff", weight: 1.5, fillColor: color(p), fillOpacity: .95 }).bindPopup(popup(p));
      }));
      layer = L.featureGroup([shapes]).addTo(m);
      function byZoom() { if (m.getZoom() >= 15) { m.removeLayer(dots); shapes.addTo(layer); } else { layer.removeLayer(shapes); dots.addTo(m); } }
      m.off("zoomend").on("zoomend", byZoom);
      layer.on("remove", function () { m.removeLayer(dots); });
      document.getElementById("m-count").textContent = fc.features.length + " farms shown";
      if (fc.features.length) m.fitBounds(shapes.getBounds(), { padding: [20, 20], maxZoom: 15 });
      byZoom();
    }
    document.getElementById("m-region").onchange = load;
    document.getElementById("m-all").onchange = load;
    await load();
  }

  // ------------------------------------------------------------------ farms

  async function viewFarms(v) {
    var f = M.store("madhyast.farmFilters") || { region: "", crop: "", area: "", tier: "", monitored: "", q: "" };
    var regions = await api("GET", "/regions"), crops = await api("GET", "/crops");
    var page = 0, size = 50;
    v.innerHTML = head("Farms", "Every registered farm, its location quality and whether satellites can monitor it.",
      M.can("farms:write") ? '<a class="btn primary" href="/field" target="_blank" rel="noopener">Register a farmer</a>' : "") +
      '<div class="card"><div class="filters" style="margin-bottom:12px">' +
      '<label class="field"><span>Search</span><input id="f-q" placeholder="Farm ID or farmer name" value="' + esc(f.q) + '"></label>' +
      '<label class="field"><span>Region</span><select id="f-region"><option value="">All</option>' + regions.map(function (r) { return '<option value="' + esc(r.code) + '">' + esc(r.name) + "</option>"; }).join("") + "</select></label>" +
      '<label class="field"><span>Crop</span><select id="f-crop"><option value="">All</option>' + crops.map(function (c) { return '<option value="' + esc(c.code) + '">' + esc(c.name) + "</option>"; }).join("") + "</select></label>" +
      '<label class="field"><span>Area (taluk, village…)</span><input id="f-area" value="' + esc(f.area) + '"></label>' +
      '<label class="field"><span>Monitoring</span><select id="f-tier"><option value="">Any</option><option value="polygon">Walked boundary</option><option value="pin">GPS pin</option><option value="none">Not monitored</option></select></label>' +
      '</div><div id="f-table"></div><div class="row" style="margin-top:10px"><button class="btn sm" id="f-prev">← Previous</button><span class="small muted" id="f-info"></span><button class="btn sm" id="f-next">Next →</button></div></div>';
    ["region", "crop", "tier"].forEach(function (k) { document.getElementById("f-" + k).value = f[k] || ""; });
    async function load() {
      f = { q: val("f-q"), region: val("f-region"), crop: val("f-crop"), area: val("f-area"), tier: val("f-tier") };
      M.store("madhyast.farmFilters", f);
      var r = await api("GET", "/farms" + qs(Object.assign({ limit: size, offset: page * size }, f)));
      document.getElementById("f-table").innerHTML = table([
        { h: "Farm", v: function (x) { return '<span class="mono">' + esc(x.external_id) + "</span>"; } },
        { h: "Farmer", v: function (x) { return esc(x.farmer); } },
        { h: "Location", v: function (x) { return esc(adminText(x.admin)); } },
        { h: "Crop", v: function (x) { return esc(x.crop || "—"); } },
        { h: "Area", num: true, v: function (x) { return x.area_ha ? fn(x.area_ha / 0.4047, 2) + " ac" : "—"; } },
        { h: "GPS", v: function (x) { return pill(x.gps_quality.replace("_", " "), x.gps_quality === "ok" ? "good" : x.gps_quality === "missing" ? "" : "warn"); } },
        { h: "Boundary", v: function (x) { return boundaryPill(x.boundary_status); } },
        { h: "Monitoring", v: function (x) { return tierPill(x.monitor_tier); } },
        { h: "Last clear image", v: function (x) { return fd(x.last_clear_obs); } },
      ], r.items, function (x) { return 'data-go="#/farm/' + x.id + '"'; });
      bindRowLinks(v);
      document.getElementById("f-info").textContent = r.total ? (page * size + 1) + "–" + Math.min((page + 1) * size, r.total) + " of " + fn(r.total) : "0 farms";
      document.getElementById("f-prev").disabled = page === 0;
      document.getElementById("f-next").disabled = (page + 1) * size >= r.total;
    }
    function val(id) { return document.getElementById(id).value.trim(); }
    var t;
    ["f-q", "f-area"].forEach(function (id) { document.getElementById(id).oninput = function () { clearTimeout(t); t = setTimeout(function () { page = 0; load(); }, 300); }; });
    ["f-region", "f-crop", "f-tier"].forEach(function (id) { document.getElementById(id).onchange = function () { page = 0; load(); }; });
    document.getElementById("f-prev").onclick = function () { page--; load(); };
    document.getElementById("f-next").onclick = function () { page++; load(); };
    await load();
  }

  async function viewFarm(v, id) {
    var f = await api("GET", "/farms/" + id);
    document.getElementById("crumb").textContent = "Farms › " + f.external_id;
    var alerts = await api("GET", "/alerts" + qs({ farm_id: id, limit: 50 }));
    var a = f.attrs || {};
    v.innerHTML = head(f.farmer + " · " + f.external_id, esc(adminText(f.admin)) + " · " + esc(f.crop || "") + " · " + esc(f.region || ""),
      (M.can("farms:write") ? '<a class="btn" href="/field#edit=' + encodeURIComponent(f.external_id) + '" target="_blank" rel="noopener">Edit / walk boundary in field app</a>' : "") +
      '<a class="btn" href="#/farms">← All farms</a>') +
      '<div class="grid g4">' + kpi("Monitoring", tierPill(f.monitor_tier)) + kpi("Boundary", boundaryPill(f.boundary_status), "",
        f.boundary_area_ha ? fn(f.boundary_area_ha / 0.4047, 2) + " ac walked · " + f.boundary_vertices + " points" : "") +
      kpi("Declared area", f.area_ha ? fn(f.area_ha / 0.4047, 2) : "—", "acres", f.plants ? fn(f.plants) + " trees" : "") +
      kpi("Last clear image", fd(f.last_clear_obs)) + "</div>" +
      (f.boundary_issues && f.boundary_issues.length ? '<div class="note ' + (f.boundary_status === "rejected" ? "crit" : "warn") + '"><span><b>Boundary check (FR-GIS-04):</b> ' + f.boundary_issues.map(esc).join("; ") + "</span></div>" : "") +
      '<div class="grid g2"><div class="card"><div class="card-head"><div><h2>Location</h2><p>Purple: walked boundary · dashed: monitoring footprint · dot: GPS point</p></div></div><div id="fm" class="map"></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>Satellite signal over time</h2><p>Farm average from cloud-free Sentinel-2 images, with daily rainfall</p></div>' +
      '<div class="right"><div class="seg" id="idx"><button class="on" data-i="NDVI">NDVI</button><button data-i="NDRE">NDRE</button><button data-i="NDMI">NDMI</button><button data-i="NDWI">NDWI</button></div></div></div>' +
      '<div style="height:360px"><canvas id="ts"></canvas></div></div></div>' +
      '<div class="grid g-side"><div class="card"><div class="card-head"><div><h2>Alerts on this farm</h2></div></div>' +
      table([{ h: "Rule", v: function (x) { return '<span class="mono">' + esc(x.rule_code) + "</span> " + esc(x.title); } },
        { h: "Status", v: function (x) { return statusPill(x.status); } }, { h: "Priority", v: function (x) { return prioPill(x.priority); } },
        { h: "Seen", v: function (x) { return fd(x.last_seen_at) + " (" + x.occurrences + "×)"; } }], alerts.items, function (x) { return 'data-go="#/alert/' + x.id + '"'; }) + "</div>" +
      '<div class="card"><div class="card-head"><div><h2>Farm record</h2></div></div><dl class="kv">' +
      [["Irrigation", f.irrigation_source || "None recorded"], ["Intercrops", (f.intercrops || []).join(", ") || "None"],
        ["Sells", { P: "Processed areca", R: "Raw areca" }[a.sale_type] || a.sale_type || "—"], ["Channel", a.channel || "—"],
        ["Yield", a.yield_qtl != null ? a.yield_qtl + " quintals" : "—"], ["Challenges", (a.challenges || []).join(", ") || "—"],
        ["Soil tested", a.soil_tested ? "Yes" : "No"], ["Insured", a.insured ? "Yes" : "No"], ["KCC", a.kcc ? "Yes" : "No"],
        ["Survey", f.survey_status], ["GPS quality", f.gps_quality], ["Weather cell", f.weather_cell_id || "—"]]
        .map(function (r) { return "<dt>" + esc(r[0]) + "</dt><dd>" + esc(r[1]) + "</dd>"; }).join("") + "</dl></div></div>";
    bindRowLinks(v);
    var m = newMap(document.getElementById("fm"), [14, 75.3], 9);
    var group = L.featureGroup().addTo(m);
    if (f.monitor_geom) L.geoJSON(f.monitor_geom, { style: { color: "#fff", weight: 2, dashArray: "5 5", fillOpacity: .05 } }).addTo(group);
    if (f.boundary) L.geoJSON(f.boundary, { style: { color: "#A98BDB", weight: 3, fillOpacity: .2 } }).addTo(group);
    if (f.gps) L.geoJSON(f.gps, { pointToLayer: function (_, ll) { return L.circleMarker(ll, { radius: 6, color: "#fff", fillColor: "#4F2D7F", fillOpacity: 1 }); } }).addTo(group);
    if (group.getLayers().length) m.fitBounds(group.getBounds(), { padding: [30, 30], maxZoom: 17 });
    var ts = await api("GET", "/farms/" + id + "/timeseries?index=NDVI&index=NDRE&index=NDMI&index=NDWI");
    function draw(idx) {
      charts.forEach(function (c) { c.destroy(); }); charts = [];
      var pts = ts.series[idx] || [];
      var brand = cssVar("--brand"), info = cssVar("--info"), muted = cssVar("--muted"), line = cssVar("--line");
      charts.push(new Chart(document.getElementById("ts"), {
        data: { datasets: [
          { type: "line", label: idx + " (farm mean)", data: pts.map(function (p) { return { x: p.date, y: p.mean }; }), borderColor: brand, backgroundColor: brand, borderWidth: 2, pointRadius: 3, yAxisID: "y" },
          { type: "line", label: "10th–90th percentile", data: pts.map(function (p) { return { x: p.date, y: p.p10 }; }), borderColor: "transparent", pointRadius: 0, fill: "+1", backgroundColor: brand + "22", yAxisID: "y" },
          { type: "line", label: "p90", data: pts.map(function (p) { return { x: p.date, y: p.p90 }; }), borderColor: "transparent", pointRadius: 0, yAxisID: "y" },
          { type: "bar", label: "Rain (mm/day)", data: ts.weather.map(function (w) { return { x: w.date, y: w.rain_mm }; }), backgroundColor: info + "66", yAxisID: "y2", barPercentage: 1, categoryPercentage: 1 },
        ] },
        options: { maintainAspectRatio: false, parsing: true, interaction: { mode: "nearest", intersect: false },
          plugins: { legend: { labels: { color: muted, filter: function (i) { return i.text !== "p90"; } } } },
          scales: { x: { type: "category", labels: Array.from(new Set(pts.map(function (p) { return p.date; }).concat(ts.weather.map(function (w) { return w.date; })))).sort(), ticks: { color: muted, maxTicksLimit: 8 }, grid: { color: line } },
            y: { position: "left", ticks: { color: muted }, grid: { color: line }, title: { display: true, text: idx, color: muted } },
            y2: { position: "right", ticks: { color: muted }, grid: { display: false }, title: { display: true, text: "mm", color: muted } } } },
      }));
    }
    draw("NDVI");
    v.querySelectorAll("#idx button").forEach(function (b) { b.onclick = function () { v.querySelectorAll("#idx button").forEach(function (x) { x.classList.toggle("on", x === b); }); draw(b.dataset.i); }; });
  }

  // ------------------------------------------------------------------ alerts

  async function viewAlerts(v) {
    var params = new URLSearchParams(location.hash.split("?")[1] || "");
    var f = { open_only: "true", rule_code: params.get("rule") || "", priority: "", area: "", mine: "" };
    v.innerHTML = head("Alerts & tasks", "Every satellite alert with the reason it fired. Assign, visit, confirm or reject in the field.") +
      '<div class="card"><div class="filters" style="margin-bottom:12px"><label class="field"><span>Status</span><select id="a-open"><option value="true">Open</option><option value="">All</option></select></label>' +
      '<label class="field"><span>Rule code</span><input id="a-rule" placeholder="e.g. R-KOL-02" value="' + esc(f.rule_code) + '"></label>' +
      '<label class="field"><span>Priority</span><select id="a-prio"><option value="">Any</option><option>high</option><option>medium</option><option>low</option></select></label>' +
      '<label class="field"><span>Area</span><input id="a-area" placeholder="taluk, village…"></label>' +
      '<label class="field"><span>Assigned</span><select id="a-mine"><option value="">Anyone</option><option value="true">Me</option></select></label></div><div id="a-table"></div></div>';
    async function load() {
      var r = await api("GET", "/alerts" + qs({ open_only: val("a-open"), rule_code: val("a-rule"), priority: val("a-prio"), area: val("a-area"), mine: val("a-mine"), programme: state.programme, limit: 200 }));
      document.getElementById("a-table").innerHTML = '<div class="small muted" style="margin-bottom:6px">' + fn(r.total) + " alerts</div>" + table([
        { h: "#", v: function (x) { return x.id; } },
        { h: "Farm", v: function (x) { return '<span class="mono">' + esc(x.farm) + "</span><br><span class='small muted'>" + esc(adminText(x.admin)) + "</span>"; } },
        { h: "Alert", v: function (x) { return '<b>' + esc(x.title) + '</b><br><span class="small muted"><span class="mono">' + esc(x.rule_code) + "</span> · " + esc((x.why || [])[0] || "") + "</span>"; } },
        { h: "Priority", v: function (x) { return prioPill(x.priority) + (x.confidence !== "high" ? " " + pill(x.confidence + " confidence") : ""); } },
        { h: "Status", v: function (x) { return statusPill(x.status); } },
        { h: "Due", v: function (x) { return fd(x.due_at); } },
        { h: "Seen", v: function (x) { return fd(x.last_seen_at) + "<br><span class='small muted'>" + x.occurrences + "×</span>"; } },
      ], r.items, function (x) { return 'data-go="#/alert/' + x.id + '"'; });
      bindRowLinks(v);
    }
    function val(id) { return document.getElementById(id).value.trim(); }
    var t;
    ["a-rule", "a-area"].forEach(function (id) { document.getElementById(id).oninput = function () { clearTimeout(t); t = setTimeout(load, 300); }; });
    ["a-open", "a-prio", "a-mine"].forEach(function (id) { document.getElementById(id).onchange = load; });
    await load();
  }

  var NEXT = { new: ["acknowledge", "assign", "reject"], acknowledged: ["assign", "start_visit", "resolve", "reject"],
    assigned: ["assign", "start_visit", "resolve", "reject"], field_visit: ["resolve", "reject"] };
  var ACTION_LABEL = { acknowledge: "Acknowledge", assign: "Assign / reassign", start_visit: "Start field visit", resolve: "Resolve", reject: "Reject (false alarm)" };

  async function viewAlert(v, id) {
    var a = await api("GET", "/alerts/" + id);
    document.getElementById("crumb").textContent = "Alerts › #" + a.id;
    var actions = (NEXT[a.status] || []).filter(function () { return M.can("alerts:write"); });
    v.innerHTML = head(a.title, '<span class="mono">' + esc(a.rule_code) + "</span> · farm " + '<a href="#/farm/' + a.farm_id + '" class="mono">' + esc(a.farm) + "</a> · " + esc(adminText(a.admin)),
      actions.map(function (x) { return '<button class="btn' + (x === "resolve" ? " primary" : x === "reject" ? " danger" : "") + '" data-act="' + x + '">' + ACTION_LABEL[x] + "</button>"; }).join("") +
      (M.can("validations:write") && ["new", "acknowledged", "assigned", "field_visit"].indexOf(a.status) >= 0 ? '<button class="btn primary" id="validate">Record field check</button>' : "")) +
      '<div class="grid g4">' + kpi("Status", statusPill(a.status)) + kpi("Priority", prioPill(a.priority), "", a.confidence + " confidence") +
      kpi("Due", fd(a.due_at)) + kpi("Seen", a.occurrences + "×", "", "first " + fd(a.first_fired_at) + ", last " + fd(a.last_seen_at)) + "</div>" +
      '<div class="grid g2"><div class="card"><div class="card-head"><div><h2>Why this alert fired</h2><p>Rule set ' + esc((a.evidence || {}).rule_set || "") + (a.evidence && a.evidence.used_fallback ? " · weather-only fallback (no clear image)" : "") + '</p></div></div>' +
      '<ul class="why">' + (a.why || []).map(function (w) { return "<li>" + esc(w) + "</li>"; }).join("") + "</ul>" +
      '<div class="note" style="margin-top:12px"><span><b>Advice:</b> ' + esc(a.advice) + "</span></div>" +
      '<details style="margin-top:12px"><summary class="small muted">Full evaluation trace</summary><pre class="mono" style="white-space:pre-wrap;max-height:320px;overflow:auto">' + esc(JSON.stringify((a.evidence || {}).trace, null, 2)) + "</pre></details></div>" +
      '<div class="card"><div class="card-head"><div><h2>History</h2></div></div><div class="timeline">' + a.events.map(function (e) {
        return '<div class="ev"><b>' + esc(e.event.replace(/_/g, " ")) + "</b> · " + esc(e.actor) + ' <span class="small muted">' + ft(e.at) + "</span>" + (e.note ? '<div class="small">' + esc(e.note) + "</div>" : "") + "</div>";
      }).join("") + "</div>" +
      (a.validations.length ? '<h3 style="margin-top:16px">Field checks</h3><div class="stack" style="margin-top:6px">' + a.validations.map(function (x) {
        return '<div class="row">' + pill(x.outcome.replace("_", " "), x.outcome === "confirmed" ? "good" : x.outcome === "not_found" ? "crit" : "warn") + ' <span class="small">' + ft(x.observed_at) + " · " + esc(x.notes) + "</span></div>";
      }).join("") + "</div>" : "") + "</div></div>";
    v.querySelectorAll("[data-act]").forEach(function (b) { b.onclick = function () { alertAction(a, b.dataset.act); }; });
    var vb = document.getElementById("validate");
    if (vb) vb.onclick = function () { validateModal(a); };
  }

  async function alertAction(a, action) {
    var officers = action === "assign" ? await api("GET", "/field-officers") : [];
    var needNote = action === "resolve" || action === "reject";
    M.modal("<h2>" + esc(ACTION_LABEL[action]) + "</h2>" +
      (action === "assign" ? '<label class="field"><span>Field officer</span><select id="m-officer">' + officers.map(function (o) {
        return '<option value="' + o.id + '">' + esc(o.name) + " — " + esc(((o.territory || {}).areas || []).join(", ")) + "</option>"; }).join("") + "</select></label>" : "") +
      '<label class="field"><span>Note' + (needNote ? " (required)" : "") + '</span><textarea id="m-note"></textarea></label>' +
      '<div class="row" style="justify-content:flex-end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="m-ok">Confirm</button></div>',
      function (el, close) {
        el.querySelector("#m-ok").onclick = async function () {
          var body = { note: el.querySelector("#m-note").value };
          if (action === "assign") body.assignee_id = Number(el.querySelector("#m-officer").value);
          await api("POST", "/alerts/" + a.id + "/actions/" + action, body);
          close(); M.toast("Alert updated"); route();
        };
      });
  }

  function validateModal(a) {
    M.modal('<h2>Record field check</h2><p class="small muted">What did you find on the farm? This trains the rules: a "not found" closes the alert as a false alarm and lowers the rule\'s precision.</p>' +
      '<div class="chips" id="v-out"><button class="chip on" data-v="confirmed">Problem confirmed</button><button class="chip" data-v="partial">Partly</button><button class="chip" data-v="not_found">Not found</button></div>' +
      '<label class="field"><span>Notes</span><textarea id="v-notes" placeholder="What you saw, how many trees affected…"></textarea></label>' +
      '<div class="row" style="justify-content:flex-end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="v-ok">Save</button></div>',
      function (el, close) {
        var out = "confirmed";
        el.querySelectorAll("#v-out .chip").forEach(function (c) { c.onclick = function () { out = c.dataset.v; el.querySelectorAll("#v-out .chip").forEach(function (x) { x.classList.toggle("on", x === c); }); }; });
        el.querySelector("#v-ok").onclick = async function () {
          await api("POST", "/alerts/" + a.id + "/validations", { outcome: out, observed_at: new Date().toISOString(), notes: el.querySelector("#v-notes").value });
          close(); M.toast("Field check saved"); route();
        };
      });
  }

  // ------------------------------------------------------------------ rules

  async function viewRules(v) {
    var progs = state.programmes;
    var prog = state.programme || (progs[0] && progs[0].code);
    var sets = prog ? await api("GET", "/rule-sets" + qs({ programme: prog })) : [];
    var today = new Date(), start = new Date(today.getFullYear() - 1, today.getMonth(), 1);
    var cal = await api("GET", "/calibration?start=" + start.toISOString().slice(0, 10) + "&end=" + today.toISOString().slice(0, 10));
    v.innerHTML = head("Rule engine", "Rules are versioned per programme. Changes go draft → review → two approvals → live, and can be simulated on past images first.",
      M.can("rules:write") && prog ? '<button class="btn primary" id="new-set">New draft rule set</button>' : "") +
      '<div class="card"><div class="card-head"><div><h2>Rule sets · ' + esc(prog || "no programme") + '</h2><p>Choose a programme in the top bar to switch</p></div></div>' +
      table([{ h: "Label", v: function (r) { return "<b>" + esc(r.label) + "</b>"; } }, { h: "Status", v: function (r) { return statusPill(r.status); } },
        { h: "Rules", num: true, v: function (r) { return r.rule_count; } }, { h: "Change note", v: function (r) { return esc(r.change_note); } },
        { h: "Approvals", v: function (r) { return r.approvals.filter(function (x) { return x.decision === "approve"; }).length + " / 2"; } },
        { h: "Activated", v: function (r) { return fd(r.activated_at); } }], sets, function (r) { return 'data-go="#/ruleset/' + r.id + '"'; }) + "</div>" +
      '<div class="card"><div class="card-head"><div><h2>Are the rules still right?</h2><p>Precision = share of field-checked alerts that were real. Recall = share of problems LRPs found that the satellite had flagged. Review below 65%.</p></div></div>' +
      table([{ h: "Rule", v: function (r) { return '<span class="mono">' + esc(r.rule_code) + "</span>"; } }, { h: "Month", v: function (r) { return esc(r.month.slice(0, 7)); } },
        { h: "Checked", num: true, v: function (r) { return r.checked; } }, { h: "Confirmed", num: true, v: function (r) { return r.confirmed; } },
        { h: "Not found", num: true, v: function (r) { return r.not_found; } },
        { h: "Precision", num: true, v: function (r) { return r.precision == null ? "—" : Math.round(r.precision * 100) + "%"; } },
        { h: "Recall", num: true, v: function (r) { return r.recall == null ? "—" : Math.round(r.recall * 100) + "%"; } },
        { h: "", v: function (r) { return r.needs_review ? pill("review", "crit") : ""; } }], cal) +
      (cal.length ? "" : '<div class="small muted">Precision appears once LRPs record field checks on alerts.</div>') + "</div>";
    bindRowLinks(v);
    var nb = document.getElementById("new-set");
    if (nb) nb.onclick = async function () {
      var tpl = await api("GET", "/templates");
      M.modal('<h2>New draft rule set</h2><label class="field"><span>Label</span><input id="n-label" placeholder="e.g. v2026.5"></label>' +
        '<label class="field"><span>Start from</span><select id="n-from"><option value="">Copy of the live set</option>' + tpl.map(function (t) { return '<option value="tpl:' + esc(t.code) + '">Template: ' + esc(t.description) + "</option>"; }).join("") + "</select></label>" +
        '<label class="field"><span>What changes and why</span><textarea id="n-note"></textarea></label>' +
        '<div class="row" style="justify-content:flex-end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="n-ok">Create draft</button></div>',
        function (el, close) {
          el.querySelector("#n-ok").onclick = async function () {
            var from = el.querySelector("#n-from").value;
            var rs = await api("POST", "/rule-sets", { programme: prog, label: el.querySelector("#n-label").value.trim(), change_note: el.querySelector("#n-note").value,
              template: from.indexOf("tpl:") === 0 ? from.slice(4) : null });
            close(); location.hash = "#/ruleset/" + rs.id;
          };
        });
    };
  }

  function scopeText(sc) {
    var p = [];
    if (sc.stages) p.push("stages: " + sc.stages.join(", "));
    if (sc.months) p.push("months: " + sc.months.join(","));
    if (sc.crops) p.push("crops: " + sc.crops.join(", "));
    if (sc.regions) p.push("regions: " + sc.regions.join(", "));
    if (sc.areas) p.push("areas: " + sc.areas.join(", "));
    if (sc.tiers && sc.tiers.length < 2) p.push(sc.tiers.join(", ") + " only");
    return p.join(" · ") || "always";
  }

  async function viewRuleSet(v, id) {
    var rs = await api("GET", "/rule-sets/" + id);
    document.getElementById("crumb").textContent = "Rule engine › " + rs.programme + " › " + rs.label;
    var me = M.session.user, draft = rs.status === "draft", tab = "rules";
    var acts = [];
    if (draft && M.can("rules:write")) acts.push('<button class="btn primary" id="rs-submit">Submit for review</button>');
    if (rs.status === "in_review" && M.can("rules:approve")) acts.push('<button class="btn danger" id="rs-reject">Reject</button><button class="btn primary" id="rs-approve">Approve</button>');
    if ((rs.status === "approved" || (rs.status === "retired" && rs.activated_at)) && M.can("rules:activate"))
      acts.push('<button class="btn primary" id="rs-activate">' + (rs.status === "retired" ? "Roll back to this set" : "Activate (go live)") + "</button>");
    v.innerHTML = head(rs.label + " · " + rs.programme, esc(rs.change_note), acts.join("") + '<a class="btn" href="#/rules">← Rule sets</a>') +
      '<div class="grid g4">' + kpi("Status", statusPill(rs.status)) + kpi("Rules", rs.rule_count) +
      kpi("Approvals", rs.approvals.filter(function (x) { return x.decision === "approve"; }).length + " / 2", "", rs.approvals.map(function (x) { return esc(x.decision + (x.comment ? ": " + x.comment : "")); }).join("<br>")) +
      kpi("Activated", fd(rs.activated_at)) + "</div>" +
      (rs.validation_errors && rs.validation_errors.length ? '<div class="note crit"><span><b>Fix before submitting:</b><br>' + rs.validation_errors.map(esc).join("<br>") + "</span></div>" : "") +
      (draft ? "" : '<div class="note">This set is ' + esc(rs.status.replace("_", " ")) + " and read-only. To change rules, create a new draft from the Rule engine page.</div>") +
      '<div class="tabs" id="rs-tabs"><button class="on" data-t="rules">Rules</button><button data-t="engine">Engine settings</button><button data-t="simulate">Simulate</button><button data-t="test">Try a rule on a farm</button><button data-t="diff">Changes</button></div><div id="rs-body"></div>';
    function setTab(t) { tab = t; v.querySelectorAll("#rs-tabs button").forEach(function (b) { b.classList.toggle("on", b.dataset.t === t); }); renderTab(); }
    v.querySelectorAll("#rs-tabs button").forEach(function (b) { b.onclick = function () { setTab(b.dataset.t); }; });
    async function renderTab() {
      var body = document.getElementById("rs-body");
      if (tab === "rules") {
        body.innerHTML = '<div class="card">' + (draft && M.can("rules:write") ? '<div class="row" style="margin-bottom:10px"><button class="btn sm" id="r-new">+ Add rule</button></div>' : "") +
          table([{ h: "Code", v: function (r) { return '<span class="mono">' + esc(r.code) + "</span>"; } }, { h: "Rule", v: function (r) { return "<b>" + esc(r.name) + "</b><br><span class='small muted'>" + esc(r.description) + "</span>"; } },
            { h: "Category", v: function (r) { return esc(r.category); } }, { h: "Severity", num: true, v: function (r) { return r.severity; } },
            { h: "Runs when", v: function (r) { return esc(scopeText(r.scope || {})); } }, { h: "Action", v: function (r) { return esc(r.action.title) + "<br>" + prioPill(r.action.priority); } },
            { h: "", v: function (r) { return r.enabled === false ? pill("disabled") : ""; } }], rs.rules, function (r) { return 'data-code="' + esc(r.code) + '"'; }) + "</div>";
        body.querySelectorAll("tr[data-code]").forEach(function (tr) { tr.onclick = function () { editRule(rs, rs.rules.filter(function (r) { return r.code === tr.dataset.code; })[0]); }; });
        var rn = document.getElementById("r-new");
        if (rn) rn.onclick = function () { editRule(rs, null); };
      } else if (tab === "engine") {
        body.innerHTML = '<div class="card"><div class="card-head"><div><h2>Engine settings</h2><p>Baseline period, what counts as a similar farm, canopy guard, weather tolerances</p></div></div>' +
          '<textarea class="code" id="eng" ' + (draft ? "" : "readonly") + ">" + esc(JSON.stringify(rs.engine, null, 2)) + "</textarea>" +
          (draft && M.can("rules:write") ? '<div class="row" style="margin-top:10px"><button class="btn primary" id="eng-save">Save engine settings</button></div>' : "") + "</div>";
        var es = document.getElementById("eng-save");
        if (es) es.onclick = async function () {
          var j; try { j = JSON.parse(document.getElementById("eng").value); } catch (e) { M.toast("Not valid JSON: " + e.message, true); return; }
          await api("PUT", "/rule-sets/" + rs.id + "/engine", j); M.toast("Engine settings saved"); route();
        };
      } else if (tab === "simulate") {
        var end = new Date(), s0 = new Date(end - 60 * 864e5);
        body.innerHTML = '<div class="card"><div class="card-head"><div><h2>Simulate on past images</h2><p>Runs this set and the live set over the same dates, without creating alerts</p></div></div>' +
          '<div class="filters"><label class="field"><span>From</span><input type="date" id="s-start" value="' + s0.toISOString().slice(0, 10) + '"></label>' +
          '<label class="field"><span>To</span><input type="date" id="s-end" value="' + end.toISOString().slice(0, 10) + '"></label>' +
          '<button class="btn primary" id="s-run">Run simulation</button></div><div id="s-out" style="margin-top:12px"></div></div>';
        document.getElementById("s-run").onclick = async function () {
          var out = document.getElementById("s-out"); out.innerHTML = '<div class="empty">Simulating…</div>';
          var r = await api("POST", "/rule-sets/" + rs.id + "/simulate", { start: document.getElementById("s-start").value, end: document.getElementById("s-end").value, step_days: 7 });
          out.innerHTML = '<div class="small muted" style="margin-bottom:6px">' + esc(r.rule_set) + " vs live " + esc(r.compared_with || "(this is the live set)") + " · " + r.truth_records + " field records used for precision</div>" +
            table([{ h: "Rule", v: function (x) { return '<span class="mono">' + esc(x.code) + "</span>"; } },
              { h: "This set: firings", num: true, v: function (x) { return x.candidate.firings; } }, { h: "Farms", num: true, v: function (x) { return x.candidate.farms; } },
              { h: "Live: firings", num: true, v: function (x) { return x.live ? x.live.firings : "—"; } }, { h: "Farms", num: true, v: function (x) { return x.live ? x.live.farms : "—"; } },
              { h: "Only in this set", num: true, v: function (x) { return x.only_candidate == null ? "—" : x.only_candidate; } },
              { h: "Only in live", num: true, v: function (x) { return x.only_live == null ? "—" : x.only_live; } },
              { h: "Precision", num: true, v: function (x) { return x.candidate.precision == null ? "—" : Math.round(x.candidate.precision * 100) + "%"; } }], r.rules);
        };
      } else if (tab === "test") {
        body.innerHTML = '<div class="card"><div class="card-head"><div><h2>Try a rule on one farm</h2><p>See exactly which conditions pass or fail, with values</p></div></div>' +
          '<div class="filters"><label class="field" style="width:260px"><span>Farm (ID or farmer)</span><input id="t-farm" list="t-list" placeholder="type to search"><datalist id="t-list"></datalist></label>' +
          '<label class="field"><span>Rule</span><select id="t-rule">' + rs.rules.map(function (r) { return '<option value="' + esc(r.code) + '">' + esc(r.code + " " + r.name) + "</option>"; }).join("") + "</select></label>" +
          '<label class="field"><span>As of</span><input type="date" id="t-date" value="' + new Date().toISOString().slice(0, 10) + '"></label><button class="btn primary" id="t-run">Evaluate</button></div><div id="t-out" style="margin-top:12px"></div></div>';
        var lookup = {};
        document.getElementById("t-farm").oninput = async function (e) {
          if (e.target.value.length < 2) return;
          var rows = await api("GET", "/farms-lookup?q=" + encodeURIComponent(e.target.value), undefined, { quiet: true });
          document.getElementById("t-list").innerHTML = rows.map(function (r) { lookup[r.external_id] = r.id; return '<option value="' + esc(r.external_id) + '">' + esc(r.farmer + " · " + r.tier) + "</option>"; }).join("");
        };
        document.getElementById("t-run").onclick = async function () {
          var fid = lookup[document.getElementById("t-farm").value];
          if (!fid) { M.toast("Pick a farm from the list", true); return; }
          var rule = rs.rules.filter(function (r) { return r.code === document.getElementById("t-rule").value; })[0];
          var r = await api("POST", "/rules/test", { rule: rule, farm_id: fid, as_of: document.getElementById("t-date").value, rule_set_id: rs.id });
          document.getElementById("t-out").innerHTML = '<div class="row">' + statusPill(r.status === "fired" ? "live" : r.status) + " <b>" + esc(r.status.replace("_", " ")) + "</b> " +
            (r.used_fallback ? pill("fallback", "warn") : "") + ' <span class="muted">' + esc(r.reason) + '</span></div><ul class="why" style="margin-top:8px">' + r.summary.map(function (s) { return "<li>" + esc(s) + "</li>"; }).join("") + "</ul>";
        };
      } else if (tab === "diff") {
        var d = await api("GET", "/rule-sets/" + rs.id + "/diff");
        body.innerHTML = '<div class="card"><div class="card-head"><div><h2>Changes vs ' + esc(d.against || "nothing") + "</h2></div></div>" +
          '<dl class="kv"><dt>Added</dt><dd>' + (d.added.join(", ") || "—") + "</dd><dt>Removed</dt><dd>" + (d.removed.join(", ") || "—") + "</dd><dt>Engine changed</dt><dd>" + (d.engine_changed ? "yes" : "no") + "</dd></dl>" +
          d.changed.map(function (c) { return '<h3 style="margin-top:14px" class="mono">' + esc(c.code) + '</h3><div class="grid g2"><pre class="mono" style="white-space:pre-wrap;max-height:300px;overflow:auto">' + esc(JSON.stringify(c.before, null, 2)) +
            '</pre><pre class="mono" style="white-space:pre-wrap;max-height:300px;overflow:auto">' + esc(JSON.stringify(c.after, null, 2)) + "</pre></div>"; }).join("") + "</div>";
      }
    }
    renderTab();
    function on(idv, fnc) { var e = document.getElementById(idv); if (e) e.onclick = fnc; }
    on("rs-submit", async function () { await api("POST", "/rule-sets/" + rs.id + "/submit", {}); M.toast("Submitted for review"); route(); });
    on("rs-approve", function () { reviewModal(rs, "approve"); });
    on("rs-reject", function () { reviewModal(rs, "reject"); });
    on("rs-activate", async function () {
      M.modal("<h2>Make " + esc(rs.label) + " live?</h2><p>The current live set of " + esc(rs.programme) + " is retired at the same moment. Every later rule run uses this set.</p>" +
        '<div class="row" style="justify-content:flex-end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="go">Activate</button></div>', function (el, close) {
        el.querySelector("#go").onclick = async function () { await api("POST", "/rule-sets/" + rs.id + "/activate"); close(); M.toast(rs.label + " is live"); route(); };
      });
    });
  }

  function reviewModal(rs, decision) {
    M.modal("<h2>" + (decision === "approve" ? "Approve " : "Reject ") + esc(rs.label) + '</h2><label class="field"><span>Comment' + (decision === "reject" ? " (required)" : "") + '</span><textarea id="c"></textarea></label>' +
      '<div class="row" style="justify-content:flex-end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="ok">' + (decision === "approve" ? "Approve" : "Reject") + "</button></div>",
      function (el, close) {
        el.querySelector("#ok").onclick = async function () {
          await api("POST", "/rule-sets/" + rs.id + "/reviews", { decision: decision, comment: el.querySelector("#c").value }); close(); M.toast("Review recorded"); route();
        };
      });
  }

  var NEW_RULE = { code: "R-NEW-01", name: "New rule", description: "", category: "other", severity: 2, enabled: true,
    scope: { stages: null, crops: null, areas: null },
    when: { all: [{ metric: "index.z_cohort", index: "NDVI", op: "<=", value: -1.5, persist: 2, label: "NDVI vs similar farms (z)" }] },
    action: { title: "Check crop condition", advice: "Visit the farm.", priority: "medium", due_days: 7, channels: ["lrp_app"] } };

  async function editRule(rs, rule) {
    var editable = rs.status === "draft" && M.can("rules:write");
    var cat = await api("GET", "/rules/catalogue");
    M.modal("<h2>" + (rule ? esc(rule.code + " · " + rule.name) : "New rule") + "</h2>" +
      '<p class="small muted">Rules are JSON. Combine conditions with <span class="mono">all</span> / <span class="mono">any</span> / <span class="mono">not</span>. Metrics: ' +
      Object.keys(cat.metrics).map(function (k) { return '<span class="mono" title="' + esc(cat.metrics[k]) + '">' + esc(k) + "</span>"; }).join(", ") +
      ". Indices: " + cat.indices.map(function (i) { return esc(i.code); }).join(", ") + ". Farm attributes: " + cat.farm_attributes.map(esc).join(", ") + ", custom.&lt;key&gt;.</p>" +
      '<textarea class="code" id="rj" ' + (editable ? "" : "readonly") + ">" + esc(JSON.stringify(rule || NEW_RULE, null, 2)) + "</textarea>" +
      '<div class="row" style="justify-content:space-between">' + (editable && rule ? '<button class="btn danger" id="rdel">Delete rule</button>' : "<span></span>") +
      '<span class="row"><button class="btn" data-close>Close</button>' + (editable ? '<button class="btn primary" id="rsave">Save rule</button>' : "") + "</span></div>",
      function (el, close) {
        el.style.width = "min(860px, 100%)";
        var s = el.querySelector("#rsave");
        if (s) s.onclick = async function () {
          var j; try { j = JSON.parse(el.querySelector("#rj").value); } catch (e) { M.toast("Not valid JSON: " + e.message, true); return; }
          await api("PUT", "/rule-sets/" + rs.id + "/rules/" + encodeURIComponent(j.code), j); close(); M.toast("Rule saved"); route();
        };
        var d = el.querySelector("#rdel");
        if (d) d.onclick = async function () { await api("DELETE", "/rule-sets/" + rs.id + "/rules/" + encodeURIComponent(rule.code)); close(); M.toast("Rule deleted"); route(); };
      });
  }

  // ------------------------------------------------------------------ configuration

  async function viewConfig(v) {
    var tab = "regions";
    v.innerHTML = head("Regions, crops & programmes", "Where and what the platform monitors. Any region on Earth, any crop. Each programme has its own rules and approvals.") +
      '<div class="tabs" id="c-tabs"><button class="on" data-t="regions">Regions</button><button data-t="crops">Crops & calendars</button><button data-t="programmes">Programmes</button><button data-t="indices">Indices</button></div><div id="c-body"></div>';
    v.querySelectorAll("#c-tabs button").forEach(function (b) { b.onclick = function () { tab = b.dataset.t; v.querySelectorAll("#c-tabs button").forEach(function (x) { x.classList.toggle("on", x === b); }); render(); }; });
    var write = M.can("config:write");
    async function render() {
      cleanup();
      var body = document.getElementById("c-body");
      if (tab === "regions") {
        var regs = await api("GET", "/regions");
        body.innerHTML = '<div class="grid g-side"><div class="card">' + (write ? '<div class="row" style="margin-bottom:10px"><button class="btn sm" id="reg-new">+ Add region</button></div>' : "") +
          table([{ h: "Code", v: function (r) { return '<span class="mono">' + esc(r.code) + "</span>"; } }, { h: "Name", v: function (r) { return esc(r.name); } }, { h: "Country", v: function (r) { return esc(r.country); } },
            { h: "Admin levels", v: function (r) { return esc((r.admin_levels || []).join(" › ")); } }, { h: "Imagery", v: function (r) { return esc(r.collections.join(", ")); } },
            { h: "Monitored farms", num: true, v: function (r) { return fn(r.monitored_farms) + " / " + fn(r.farms); } }], regs, function (r) { return 'data-reg="' + esc(r.code) + '"'; }) +
          '</div><div class="card"><div id="rmap" class="map" style="height:360px"></div></div></div>';
        var m = newMap(document.getElementById("rmap"), [14, 75], 5), g = L.featureGroup().addTo(m);
        for (var i = 0; i < regs.length; i++) { var full = await api("GET", "/regions/" + regs[i].code); L.geoJSON(full.geometry, { style: { color: "#A98BDB", weight: 2, fillOpacity: .1 } }).bindTooltip(esc(full.name)).addTo(g); }
        if (g.getLayers().length) m.fitBounds(g.getBounds());
        body.querySelectorAll("tr[data-reg]").forEach(function (tr) { tr.onclick = async function () { regionModal(await api("GET", "/regions/" + tr.dataset.reg)); }; });
        var rn = document.getElementById("reg-new"); if (rn) rn.onclick = function () { regionModal(null); };
      } else if (tab === "crops") {
        var crops = await api("GET", "/crops");
        body.innerHTML = '<div class="card">' + (write ? '<div class="row" style="margin-bottom:10px"><button class="btn sm" id="crop-new">+ Add crop</button></div>' : "") +
          table([{ h: "Code", v: function (c) { return '<span class="mono">' + esc(c.code) + "</span>"; } }, { h: "Crop", v: function (c) { return "<b>" + esc(c.name) + "</b> <i class='muted'>" + esc(c.scientific_name) + "</i>"; } },
            { h: "Type", v: function (c) { return esc(c.crop_type); } }, { h: "Canopy NDVI minimum", num: true, v: function (c) { return c.canopy_ndvi_min == null ? "— (no location check)" : c.canopy_ndvi_min; } }],
          crops, function (c) { return 'data-crop="' + esc(c.code) + '"'; }) + "</div>";
        body.querySelectorAll("tr[data-crop]").forEach(function (tr) { tr.onclick = function () { cropModal(crops.filter(function (c) { return c.code === tr.dataset.crop; })[0]); }; });
        var cn = document.getElementById("crop-new"); if (cn) cn.onclick = function () { cropModal(null); };
      } else if (tab === "programmes") {
        var ps = await api("GET", "/programmes");
        body.innerHTML = '<div class="card">' + (write ? '<div class="row" style="margin-bottom:10px"><button class="btn sm" id="prog-new">+ New programme</button></div>' : "") +
          table([{ h: "Code", v: function (p) { return '<span class="mono">' + esc(p.code) + "</span>"; } }, { h: "Name", v: function (p) { return "<b>" + esc(p.name) + "</b>"; } },
            { h: "Regions", v: function (p) { return esc(p.regions.join(", ") || "all"); } }, { h: "Crops", v: function (p) { return esc(p.crops.join(", ") || "all"); } },
            { h: "Live rule set", v: function (p) { return p.live_rule_set ? pill(p.live_rule_set, "good") : pill("none yet", "warn"); } }], ps) + "</div>";
        var pn = document.getElementById("prog-new"); if (pn) pn.onclick = programmeModal;
      } else {
        var idx = await api("GET", "/indices");
        body.innerHTML = '<div class="card"><p class="small muted" style="margin-top:0">Band maths over canonical band names (Sentinel-2: B02 B03 B04 B05 B08 B8A B11 B12; Sentinel-1: vv vh). Changes apply to images processed afterwards.</p>' +
          table([{ h: "Code", v: function (i) { return '<span class="mono">' + esc(i.code) + "</span>"; } }, { h: "Name", v: function (i) { return esc(i.name); } }, { h: "Collection", v: function (i) { return esc(i.collection); } },
            { h: "Formula", v: function (i) { return '<span class="mono">' + esc(i.expression) + "</span>"; } }, { h: "Valid range", v: function (i) { return i.valid_min + " … " + i.valid_max; } }], idx) + "</div>";
      }
    }
    function slug(t) { return t.normalize("NFKD").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 36); }
    function freeCode(name, taken) { var b = slug(name) || "x", c = b, n = 2; while (taken.indexOf(c) >= 0) c = b + "-" + n++; return c; }
    async function regionModal(r) {
      var countries = await api("GET", "/geo/countries"), taken = (await api("GET", "/regions")).map(function (x) { return x.code; });
      var cname = {}; countries.forEach(function (c) { cname[c.code] = c.name; });
      M.modal("<h2>" + (r ? "Edit " + esc(r.name) : "New region") + '</h2>' +
        '<div class="grid g2"><label class="field"><span>Country</span><input id="r-country" list="r-countries" autocomplete="off" placeholder="Type to search" value="' + esc(r ? cname[r.country] || r.country : "India") + '"><datalist id="r-countries">' +
        countries.map(function (c) { return '<option value="' + esc(c.name) + '">'; }).join("") + "</datalist></label>" +
        '<label class="field"><span>Timezone</span><input id="r-tz" value="' + esc(r ? r.timezone : "Asia/Kolkata") + '"></label></div>' +
        '<div id="r-pick"><div class="grid g2"><label class="field"><span>District</span><input id="r-district" list="r-districts" autocomplete="off" placeholder="Type a district name"><datalist id="r-districts"></datalist></label>' +
        '<label class="field"><span>State (filled from district)</span><input id="r-state" readonly></label></div>' +
        '<label class="field"><span>Villages (optional; leave empty for the whole district)</span><input id="r-village" list="r-villages" autocomplete="off" placeholder="Pick a district first" disabled><datalist id="r-villages"></datalist></label>' +
        '<div class="chips" id="r-chips"></div></div>' +
        '<div class="small muted" id="r-note" style="margin:6px 0"></div>' +
        '<div class="grid g2"><label class="field"><span>Name</span><input id="r-name" value="' + esc(r ? r.name : "") + '"></label><label class="field"><span>Code (automatic)</span><input id="r-code" readonly value="' + esc(r ? r.code : "") + '"></label></div>' +
        '<label class="field"><span>Admin levels, top-down</span><input id="r-levels" value="' + esc(r ? (r.admin_levels || []).join(", ") : "state, district, village") + '"></label>' +
        '<details><summary class="small">Boundary (filled automatically; edit only if needed)</summary><textarea class="code" style="min-height:120px" id="r-geom">' + esc(r ? JSON.stringify(r.geometry) : "") + "</textarea></details>" +
        '<div class="row" style="justify-content:flex-end"><button class="btn" data-close>Cancel</button>' + (write ? '<button class="btn primary" id="r-ok">Save region</button>' : "") + "</div>",
        function (el, close) {
          var $ = function (id) { return el.querySelector(id); };
          var district = null, villages = [], found = {}, timer;
          function country() { var v = $("#r-country").value.trim().toLowerCase(); return countries.filter(function (c) { return c.name.toLowerCase() === v || c.code.toLowerCase() === v; })[0]; }
          function note(t) { $("#r-note").textContent = t; }
          function countryChanged() {
            var c = country(); district = null; villages = []; chips();
            $("#r-district").value = $("#r-state").value = ""; $("#r-village").value = ""; $("#r-village").disabled = true;
            $("#r-pick").hidden = !(c && c.has_boundaries);
            note(c && !c.has_boundaries ? "No district or village boundaries are loaded for " + c.name + ". Paste the boundary below." : "");
          }
          // two villages of a district can share a name: number the repeats so each can be picked
          function label(a, level, seen) { var n = seen[a.name] = (seen[a.name] || 0) + 1; return level === 2 ? a.name + " — " + (a.parent || "state unknown") : n > 1 ? a.name + " (" + n + ")" : a.name; }
          function lookup(input, list, level, parent) {
            clearTimeout(timer);
            timer = setTimeout(async function () {
              var c = country(); if (!c) return;
              var rows = await api("GET", "/geo/areas?country=" + c.code + "&level=" + level + "&q=" + encodeURIComponent(input.value) + (parent ? "&parent_id=" + parent : ""), undefined, { quiet: true });
              var seen = {}, labels = rows.map(function (a) { var t = label(a, level, seen); found[t] = a; return t; });
              list.innerHTML = labels.map(function (t) { return '<option value="' + esc(t) + '">'; }).join("");
            }, 200);
          }
          async function fill() {
            var ids = villages.length ? villages.map(function (v) { return v.id; }) : district ? [district.id] : [];
            if (!ids.length) { $("#r-geom").value = ""; return; }
            $("#r-geom").value = JSON.stringify(await api("GET", "/geo/boundary?" + ids.map(function (i) { return "ids=" + i; }).join("&")));
            var name = villages.length === 1 ? villages[0].name + ", " + district.name : villages.length ? district.name + " (" + villages.length + " villages)" : district.name;
            $("#r-name").value = name; if (!r) $("#r-code").value = freeCode(name, taken);
            note("Boundary filled from " + (villages.length ? villages.length + " village(s)" : "the district") + ".");
          }
          function chips() {
            $("#r-chips").innerHTML = villages.map(function (v, i) { return '<button type="button" class="chip on" data-i="' + i + '" aria-label="Remove ' + esc(v.name) + '">' + esc(v.name) + " ✕</button>"; }).join("");
            el.querySelectorAll("#r-chips .chip").forEach(function (b) { b.onclick = function () { villages.splice(Number(b.dataset.i), 1); chips(); fill(); }; });
          }
          $("#r-country").onchange = countryChanged;
          $("#r-district").oninput = function () {
            var a = found[this.value];
            if (!a) { lookup(this, $("#r-districts"), 2); return; }
            district = a; villages = []; found = {}; found[this.value] = a; chips(); $("#r-villages").innerHTML = ""; $("#r-state").value = a.parent || ""; $("#r-village").disabled = false; $("#r-village").placeholder = "Type a village name"; fill();
          };
          $("#r-village").oninput = $("#r-village").onfocus = function () {
            var a = found[this.value];
            if (!a) { if (district) lookup(this, $("#r-villages"), 3, district.id); return; }
            if (!villages.some(function (v) { return v.id === a.id; })) villages.push(a);
            this.value = ""; chips(); fill();
          };
          $("#r-name").onchange = function () { if (!r) $("#r-code").value = freeCode(this.value, taken); };
          var c0 = country(); $("#r-pick").hidden = !(c0 && c0.has_boundaries);
          if (c0 && !c0.has_boundaries) note("Boundary lists are not loaded for " + c0.name + ". Paste the boundary below.");
          var ok = $("#r-ok");
          if (ok) ok.onclick = async function () {
            var c = country(), geom = $("#r-geom").value.trim();
            if (!c) { M.toast("Pick a country from the list", true); return; }
            if (!$("#r-code").value || !$("#r-name").value.trim()) { M.toast("Pick a district or type a name", true); return; }
            var body = { name: $("#r-name").value.trim(), country: c.code, timezone: $("#r-tz").value,
              admin_levels: $("#r-levels").value.split(",").map(function (s) { return s.trim(); }).filter(Boolean) };
            if (geom) { try { body.geometry = JSON.parse(geom); } catch (e) { M.toast("Boundary is not valid JSON", true); return; } }
            else if (!r) { M.toast("Pick a district to fill the boundary", true); return; }
            var saved = await api("PUT", "/regions/" + encodeURIComponent($("#r-code").value), body); close();
            M.toast(saved.pull_ids && saved.pull_ids.length ? "Region saved. Fetching the last 120 days of images (pull #" + saved.pull_ids.join(", #") + ")" : saved.pull_note || "Region saved"); render();
          };
        });
    }
    async function cropModal(c) {
      var cals = c ? await api("GET", "/crops/" + c.code + "/calendars") : [];
      var regs = await api("GET", "/regions");
      M.modal("<h2>" + (c ? esc(c.name) : "New crop") + '</h2><div class="grid g2"><label class="field"><span>Code (automatic)</span><input id="c-code" readonly value="' + esc(c ? c.code : "") + '"></label>' +
        '<label class="field"><span>Name</span><input id="c-name" value="' + esc(c ? c.name : "") + '"></label><label class="field"><span>Type</span><select id="c-type"><option>perennial</option><option>annual</option><option>biennial</option></select></label>' +
        '<label class="field"><span>Canopy NDVI minimum</span><input id="c-ndvi" type="number" step="0.01" value="' + (c && c.canopy_ndvi_min != null ? c.canopy_ndvi_min : "") + '"><small>Blank for annual crops</small></label></div>' +
        '<h3>Crop calendar</h3><p class="small muted" style="margin:0">Named stages (MM-DD). Rules can run only in chosen stages. Ranges may wrap the year end.</p>' +
        '<label class="field"><span>Region</span><select id="c-reg"><option value="default">Default (all regions)</option>' + regs.map(function (r) { return '<option value="' + esc(r.code) + '">' + esc(r.name) + "</option>"; }).join("") + "</select></label>" +
        '<textarea class="code" style="min-height:180px" id="c-cal"></textarea>' +
        '<div class="row" style="justify-content:flex-end"><button class="btn" data-close>Close</button>' + (write || M.can("calendars:write") ? '<button class="btn" id="c-calsave">Save calendar</button>' : "") + (write ? '<button class="btn primary" id="c-ok">Save crop</button>' : "") + "</div>",
        function (el, close) {
          el.querySelector("#c-type").value = c ? c.crop_type : "perennial";
          if (!c) el.querySelector("#c-name").oninput = async function () {
            var taken = (await api("GET", "/crops", undefined, { quiet: true })).map(function (x) { return x.code; });
            el.querySelector("#c-code").value = this.value.trim() ? freeCode(this.value, taken) : "";
          };
          function showCal() {
            var reg = el.querySelector("#c-reg").value, cal = cals.filter(function (x) { return (x.region || "default") === reg; })[0];
            el.querySelector("#c-cal").value = JSON.stringify(cal ? cal.stages : [{ name: "growing", start: "06-01", end: "10-31" }], null, 2);
          }
          var withCal = cals[0] && cals[0].region; if (withCal) el.querySelector("#c-reg").value = withCal;
          showCal(); el.querySelector("#c-reg").onchange = showCal;
          var cs = el.querySelector("#c-calsave");
          if (cs) cs.onclick = async function () {
            var st; try { st = JSON.parse(el.querySelector("#c-cal").value); } catch (e) { M.toast("Calendar is not valid JSON", true); return; }
            await api("PUT", "/crops/" + encodeURIComponent(el.querySelector("#c-code").value) + "/calendars/" + el.querySelector("#c-reg").value, { stages: st }); M.toast("Calendar saved");
          };
          var ok = el.querySelector("#c-ok");
          if (ok) ok.onclick = async function () {
            var nd = el.querySelector("#c-ndvi").value;
            await api("PUT", "/crops/" + encodeURIComponent(el.querySelector("#c-code").value.trim()), { name: el.querySelector("#c-name").value, crop_type: el.querySelector("#c-type").value,
              canopy_ndvi_min: nd === "" ? null : Number(nd) }); close(); M.toast("Crop saved"); render();
          };
        });
    }
    async function programmeModal() {
      var regs = await api("GET", "/regions"), crops = await api("GET", "/crops"), tpl = await api("GET", "/templates");
      M.modal('<h2>New programme</h2><p class="small muted" style="margin:0">A programme is a set of regions × crops with its own rules, approvals and alerts. It starts with a draft rule set from the chosen template.</p>' +
        '<div class="grid g2"><label class="field"><span>Code</span><input id="p-code" placeholder="coffee-minas"></label><label class="field"><span>Name</span><input id="p-name" placeholder="Coffee, Sul de Minas"></label></div>' +
        '<label class="field"><span>Regions</span><select id="p-reg" multiple size="4">' + regs.map(function (r) { return '<option value="' + esc(r.code) + '">' + esc(r.name) + "</option>"; }).join("") + "</select></label>" +
        '<label class="field"><span>Crops</span><select id="p-crop" multiple size="5">' + crops.map(function (c) { return '<option value="' + esc(c.code) + '">' + esc(c.name) + "</option>"; }).join("") + "</select></label>" +
        '<label class="field"><span>Starter rules</span><select id="p-tpl">' + tpl.map(function (t) { return '<option value="' + esc(t.code) + '">' + esc(t.description) + "</option>"; }).join("") + "</select></label>" +
        '<div class="row" style="justify-content:flex-end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="p-ok">Create programme</button></div>',
        function (el, close) {
          el.querySelector("#p-ok").onclick = async function () {
            function sel(id) { return Array.from(el.querySelector(id).selectedOptions).map(function (o) { return o.value; }); }
            var r = await api("POST", "/programmes", { code: el.querySelector("#p-code").value.trim(), name: el.querySelector("#p-name").value.trim(), regions: sel("#p-reg"), crops: sel("#p-crop"), template: el.querySelector("#p-tpl").value });
            close(); M.toast("Programme created with draft " + r.draft_rule_set.label);
            state.programmes = await api("GET", "/programmes"); location.hash = "#/ruleset/" + r.draft_rule_set.id; shellRefresh();
          };
        });
    }
    render();
  }

  // ------------------------------------------------------------------ operations

  async function viewOps(v) {
    var canRun = M.can("pipeline:run");
    var regs = await api("GET", "/regions");
    v.innerHTML = head("Pipeline", "Imagery search, processing, weather, rule runs and schedules.",
      canRun ? '<button class="btn" id="o-weather">Fetch weather</button><button class="btn" id="o-eval">Run rules now</button><button class="btn primary" id="o-ingest">Search new images</button>' : "") +
      '<div class="grid g2"><div class="card"><div class="card-head"><div><h2>Recent jobs</h2><p>Queued work and its result. Run <span class="mono">scripts/run-local.sh</span> keeps a worker running.</p></div><div class="right"><button class="btn sm" id="o-refresh">Refresh</button></div></div><div id="o-jobs"></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>Schedules</h2><p>Cron in UTC. Edit to change frequency.</p></div></div><div id="o-sched"></div></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>Satellite scenes</h2><p>Sentinel-2 and Sentinel-1 images found over monitored farms</p></div></div><div id="o-scenes"></div></div>';
    async function load() {
      var jobs = canRun ? await api("GET", "/jobs?limit=25") : [];
      document.getElementById("o-jobs").innerHTML = canRun ? table([{ h: "#", v: function (j) { return j.id; } }, { h: "Kind", v: function (j) { return esc(j.kind.replace(/_/g, " ")); } },
        { h: "Status", v: function (j) { return statusPill(j.status); } }, { h: "Created", v: function (j) { return ft(j.created_at); } },
        { h: "Result", v: function (j) { return '<span class="small mono">' + esc(j.last_error ? j.last_error.split("\n")[0] : JSON.stringify(j.result || "").slice(0, 120)) + "</span>"; } },
        { h: "", v: function (j) { return j.status === "dead" ? '<button class="btn sm" data-retry="' + j.id + '">Retry</button>' : ""; } }], jobs) : '<div class="empty">No access.</div>';
      document.querySelectorAll("[data-retry]").forEach(function (b) { b.onclick = async function () { await api("POST", "/jobs/" + b.dataset.retry + "/retry"); load(); }; });
      var sch = canRun ? await api("GET", "/schedules") : [];
      document.getElementById("o-sched").innerHTML = table([{ h: "Schedule", v: function (s) { return esc(s.name); } }, { h: "Cron", v: function (s) { return '<span class="mono">' + esc(s.cron) + "</span>"; } },
        { h: "Enabled", v: function (s) { return s.enabled ? pill("on", "good") : pill("off"); } }, { h: "Next run", v: function (s) { return ft(s.next_run_at); } },
        { h: "", v: function (s) { return M.can("admin:schedules") ? '<button class="btn sm" data-sch="' + esc(s.name) + '" data-cron="' + esc(s.cron) + '" data-en="' + s.enabled + '">Edit</button>' : ""; } }], sch);
      document.querySelectorAll("[data-sch]").forEach(function (b) { b.onclick = function () {
        M.modal("<h2>" + esc(b.dataset.sch) + '</h2><label class="field"><span>Cron (UTC)</span><input id="s-cron" value="' + esc(b.dataset.cron) + '"></label><label class="row"><input type="checkbox" id="s-en" style="width:auto;min-height:0" ' + (b.dataset.en === "true" ? "checked" : "") + '> Enabled</label>' +
          '<div class="row" style="justify-content:flex-end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="s-ok">Save</button></div>', function (el, close) {
          el.querySelector("#s-ok").onclick = async function () { await api("PATCH", "/schedules/" + b.dataset.sch, { cron: el.querySelector("#s-cron").value, enabled: el.querySelector("#s-en").checked }); close(); load(); };
        }); }; });
      var sc = await api("GET", "/scenes?limit=40");
      document.getElementById("o-scenes").innerHTML = '<div class="small muted" style="margin-bottom:6px">' + fn(sc.total) + " scenes</div>" + table([{ h: "Acquired", v: function (s) { return ft(s.acquired_at); } },
        { h: "Satellite", v: function (s) { return esc(s.platform || s.collection); } }, { h: "Tile / orbit", v: function (s) { return '<span class="mono">' + esc(s.tile_id || "") + "</span>"; } },
        { h: "Cloud", num: true, v: function (s) { return s.cloud_pct == null ? "—" : Math.round(s.cloud_pct) + "%"; } }, { h: "Source", v: function (s) { return esc(s.provider); } },
        { h: "Status", v: function (s) { return statusPill(s.status); } }, { h: "Result", v: function (s) { return esc(s.status_reason || ""); } }], sc.items);
    }
    function on(idv, f) { var e = document.getElementById(idv); if (e) e.onclick = f; }
    on("o-refresh", load);
    on("o-weather", async function () { await api("POST", "/pipeline/weather"); M.toast("Weather fetch queued"); load(); });
    on("o-eval", async function () { await api("POST", "/pipeline/evaluate", { programme: state.programme }); M.toast("Rule run queued"); load(); });
    on("o-ingest", function () {
      var end = new Date(), s0 = new Date(end - 10 * 864e5);
      M.modal('<h2>Search new satellite images</h2><label class="field"><span>Collection</span><select id="i-col"><option value="sentinel-2-l2a">Sentinel-2 (optical, 10 m)</option><option value="sentinel-1-rtc">Sentinel-1 (radar)</option></select></label>' +
        '<label class="field"><span>Region</span><select id="i-reg"><option value="">All enabled regions</option>' + regs.map(function (r) { return '<option value="' + esc(r.code) + '">' + esc(r.name) + "</option>"; }).join("") + "</select></label>" +
        '<div class="grid g2"><label class="field"><span>From</span><input type="date" id="i-s" value="' + s0.toISOString().slice(0, 10) + '"></label><label class="field"><span>To</span><input type="date" id="i-e" value="' + end.toISOString().slice(0, 10) + '"></label></div>' +
        '<div class="row" style="justify-content:flex-end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="i-ok">Search</button></div>', function (el, close) {
        el.querySelector("#i-ok").onclick = async function () {
          await api("POST", "/pipeline/ingest", { collection: el.querySelector("#i-col").value, region: el.querySelector("#i-reg").value || null, start: el.querySelector("#i-s").value, end: el.querySelector("#i-e").value });
          close(); M.toast("Image search queued; the worker processes new scenes"); load();
        };
      });
    });
    await load();
  }

  // ------------------------------------------------------------------ boot

  async function shellRefresh() { shell(); route(); }

  VIEWS.registry = viewFarms;
  VIEWS.rules = viewRules;
  VIEWS.config = viewConfig;
  VIEWS.ops = viewOps;
  window.MC = {
    register: function (id, fnc) { VIEWS[id] = fnc; },
    api: api, esc: esc, fd: fd, ft: ft, fn: fn, pill: pill, statusPill: statusPill, prioPill: prioPill, tierPill: tierPill,
    boundaryPill: boundaryPill, adminText: adminText, qs: qs, kpi: kpi, head: head, table: table, bindRowLinks: bindRowLinks,
    newMap: newMap, cssVar: cssVar, state: state, route: route,
    addChart: function (c) { charts.push(c); return c; }, addMap: function (m) { maps.push(m); return m; },
    viewOps: viewOps,
  };

  async function boot() {
    var theme = M.store("madhyast.theme"); if (theme) document.documentElement.dataset.theme = theme;
    if (!M.session) { await M.renderLogin(root, "Madhyast Satellite Intelligence", "Web console"); return; }
    try { state.programmes = await api("GET", "/programmes"); } catch (e) { return; }
    if (state.programme && !state.programmes.some(function (p) { return p.code === state.programme; })) state.programme = null;
    shell();
    window.addEventListener("hashchange", route);
    route();
  }
  setTimeout(boot, 0);  // after sat-views.js has registered its screens
})();
