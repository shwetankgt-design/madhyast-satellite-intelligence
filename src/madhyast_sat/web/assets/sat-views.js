/* Satellite Intelligence screens, aligned with the v2 design and fed by real data.
   Today · Coverage & enrolment · Farmers & plots · Exception dashboard · Command centre · Plot intelligence ·
   Imagery pipeline · Workflow board (+ item detail) · Field & farmer app · Rule calibration · Requirements */
(function () {
  "use strict";
  var C = window.MC, api = C.api, esc = C.esc, fd = C.fd, ft = C.ft, fn = C.fn, pill = C.pill, sp = C.statusPill,
    pp = C.prioPill, kpi = C.kpi, table = C.table, qs = C.qs, state = C.state;
  var STATUS_COLOR = { Healthy: "--good", Monitor: "--warn", Act: "--crit", None: "--muted" };
  var ZONE_COLOR = { healthy: "#2E9E62", nutrient_stress: "#E0A326", water_stress: "#D9622B", waterlogged: "#2F7DD1",
    low_vigour: "#8E5CC4", cloudy: "#9A93A6" };
  var ZONE_LABEL = { healthy: "Healthy", nutrient_stress: "Nutrient stress", water_stress: "Water stress",
    waterlogged: "Waterlogged", low_vigour: "Low vigour / late", cloudy: "Cloudy" };
  var STAGE = { new: "New", in_review: "In review", approved: "Approved", in_field: "In field", verified: "Verified", closed: "Closed" };
  var TYPE = { crop: "Crop action", enrol: "Boundary walk", dq: "Data fix" };
  var ACTION = { review: "Start review", approve: "Approve", dispatch: "Send to LRP", assign: "Reassign LRP", close: "Close", reject: "Reject" };
  var col = function (v) { return C.cssVar(v); };

  function head(label, title, q, tags, actions) {
    return '<div class="page-head"><div><div class="head-label">' + label + "</div><h1>" + esc(title) + "</h1>" +
      (q ? '<p class="q">' + q + "</p>" : "") +
      (tags ? '<div class="tags">' + tags.map(function (t) { return '<span class="tag">' + t + "</span>"; }).join("") + "</div>" : "") +
      "</div>" + (actions ? '<div class="actions">' + actions + "</div>" : "") + "</div>";
  }
  function help(title, items, open) {
    return '<details class="help"' + (open ? " open" : "") + "><summary>" + esc(title) + '</summary><div class="help-body">' +
      items.map(function (i) { return "<div><b>" + esc(i[0]) + "</b>" + i[1] + "</div>"; }).join("") + "</div></details>";
  }
  function stackBar(c) {
    var t = (c.Healthy || 0) + (c.Monitor || 0) + (c.Act || 0) + (c.None || 0) || 1;
    return '<div class="stack-bar">' + ["Healthy", "Monitor", "Act", "None"].map(function (k) {
      return c[k] ? '<i title="' + k + ": " + c[k] + '" style="width:' + (100 * c[k] / t) + "%;background:var(" + STATUS_COLOR[k] + ')"></i>' : "";
    }).join("") + "</div>";
  }
  var legendStatus = '<div class="legend"><span><i class="sw" style="background:var(--good)"></i>Healthy: within normal range</span><span><i class="sw" style="background:var(--warn)"></i>Monitor: drifting, check soon</span><span><i class="sw" style="background:var(--crit)"></i>Act: action needed</span><span><i class="sw" style="background:var(--muted)"></i>No usable signal / location check</span></div>';
  function z(v) { return v == null ? "—" : '<span style="color:' + (Math.abs(v) >= 1.5 ? "var(--crit)" : "inherit") + '">' + (v > 0 ? "+" : "") + v.toFixed(2) + "</span>"; }
  function num(v, dp) { return v == null ? "—" : Number(v).toFixed(dp == null ? 2 : dp); }

  // ---------------------------------------------------------------- farm map with layers (Today / Command centre)

  async function farmMap(el, mode, legendEl) {
    var res = await Promise.all([api("GET", "/map/farms?monitored_only=false"), api("GET", "/health" + qs({ programme: state.programme }))]);
    var byId = {}; res[1].forEach(function (r) { byId[r.farm_id] = r; });
    var m = C.newMap(el), layer = null;
    function color(p) {
      var h = byId[p.id];
      if (mode === "tier") return p.tier === "polygon" ? col("--good") : p.tier === "pin" ? col("--info") : "#9A93A6";
      if (!h) return "#9A93A6";
      if (mode === "risk") return h.risk >= 60 ? col("--crit") : h.risk >= 35 ? col("--warn") : h.risk > 0 ? col("--info") : "#B8B2C3";
      if (mode === "fresh") return h.data_age_days == null ? "#9A93A6" : h.data_age_days <= 6 ? col("--good") : h.data_age_days <= 12 ? col("--warn") : col("--crit");
      return col(STATUS_COLOR[h.status]);
    }
    function draw() {
      if (layer) layer.remove();
      layer = L.layerGroup(res[0].features.map(function (f) {
        var g = L.geoJSON(f), c = g.getBounds().getCenter(), p = f.properties, h = byId[p.id];
        return L.circleMarker(c, { radius: p.tier === "none" ? 3 : 6, color: "#fff", weight: 1, fillColor: color(p), fillOpacity: .9 })
          .bindPopup("<b>" + esc(p.farmer) + "</b><br>" + esc(p.external_id) + "<br>" + (h ? "Status <b>" + h.status + "</b> · risk " + h.risk + (h.issue ? "<br>" + esc(h.issue) : "") : "Not monitored by satellite") +
            '<br><a href="#/plot/' + p.id + '">Open plot intelligence →</a>');
      })).addTo(m);
      var legends = { health: legendStatus,
        risk: '<div class="legend"><span><i class="sw" style="background:var(--crit)"></i>Risk ≥ 60 (act this week)</span><span><i class="sw" style="background:var(--warn)"></i>35–59 (watch)</span><span><i class="sw" style="background:var(--info)"></i>&lt; 35</span><span><i class="sw" style="background:#B8B2C3"></i>No flag</span></div>',
        tier: '<div class="legend"><span><i class="sw" style="background:var(--good)"></i>Walked boundary (zone-level)</span><span><i class="sw" style="background:var(--info)"></i>GPS point only (plot-level)</span><span><i class="sw" style="background:#9A93A6"></i>Not monitored</span></div>',
        fresh: '<div class="legend"><span><i class="sw" style="background:var(--good)"></i>Clear image ≤ 6 days</span><span><i class="sw" style="background:var(--warn)"></i>7–12 days</span><span><i class="sw" style="background:var(--crit)"></i>Stale &gt; 12 days</span></div>' };
      if (legendEl) legendEl.innerHTML = legends[mode];
    }
    draw();
    var mon = res[0].features.filter(function (f) { return byId[f.properties.id]; });
    if (mon.length) m.fitBounds(L.geoJSON({ type: "FeatureCollection", features: mon }).getBounds(), { padding: [20, 20] });
    return { setMode: function (md) { mode = md; draw(); }, health: res[1] };
  }
  function segBind(el, cb) {
    el.querySelectorAll("button").forEach(function (b) {
      b.onclick = function () { el.querySelectorAll("button").forEach(function (x) { x.classList.toggle("on", x === b); }); cb(b.dataset.v); };
    });
  }

  // ---------------------------------------------------------------- Today

  C.register("today", async function (v) {
    var o = await api("GET", "/overview" + qs({ programme: state.programme }));
    var a = o.attention, st = o.status;
    var acts = o.signals.slice(0, 6);
    v.innerHTML = head(esc(M.session.user.name || "") + " · " + new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" }),
      "Here is what needs you today.", "Crop health across the monitored farms, from the latest usable satellite images, and the decisions waiting for you.", null,
      '<a class="btn" href="#/coverage">See coverage</a><a class="btn primary" href="#/workflow">Open workflow board</a>') +
      help("How to read this screen", [["Needs your attention", "Decisions waiting for you. Each card opens the screen where you act."],
        ["Key numbers", "Farm status comes from the latest usable image: each farmer label is compared with similar farms (z-score)."],
        ["Map", "One dot per farm. Switch colour by crop health, risk or how well the farm is mapped."],
        ["Real data", "Farmers from the 17 Nov 2026 survey; indices from real Sentinel-2 images; weather from NASA POWER."]]) +
      '<div class="grid g4">' + [["Awaiting approval", a.awaiting_approval, "High-priority, low-confidence or stale items (FR-AI-01)", "#/workflow"],
        ["Overdue in the field", a.overdue, "Past due date; " + a.escalated + " escalated", "#/workflow"],
        ["Boundary walks open", a.boundary_walks_open, "Requested to raise zone-level coverage", "#/coverage"],
        ["Data fixes open", a.data_fixes_open, "Location and survey records to correct", "#/coverage"]].map(function (x) {
        return '<a class="card attn" href="' + x[3] + '"><span class="label">' + esc(x[0]) + '</span><span class="v">' + x[1] + '</span><span class="small muted">' + esc(x[2]) + "</span></a>";
      }).join("") + "</div>" +
      '<div class="grid g4">' + kpi("Monitored farms", fn(o.farms_monitored), "", fn(o.observed_last_pass) + " observed on the last pass (" + fd(o.last_pass) + ")") +
      kpi("Need action", fn(st.Act || 0), "farms", "Act status: a label is 2+ SD below similar farms, or a serious open action") +
      kpi("Watch", fn(st.Monitor || 0), "farms", "Monitor status: drifting 1–2 SD from similar farms") +
      kpi("Data freshness", o.freshness_median_days == null ? "—" : o.freshness_median_days, "days median", Math.round(100 * (o.stale_share || 0)) + "% of farms older than the stale limit") + "</div>" +
      '<div class="grid g2"><div class="card"><div class="card-head"><div><h2>Monitored farms on the map</h2><p>Click a dot to open the farm</p></div>' +
      '<div class="seg" id="t-layer"><button class="on" data-v="health">Crop health</button><button data-v="risk">Risk score</button><button data-v="tier">Mapping level</button></div></div>' +
      '<div id="t-map" class="map"></div><div id="t-leg" style="margin-top:8px"></div></div>' +
      '<div class="grid" style="align-content:start"><div class="card"><div class="card-head"><div><h2>Crop health by taluk</h2><p>Share of monitored farms in each status</p></div></div>' +
      o.by_taluk.map(function (t) { return '<div style="margin-bottom:10px"><div class="row" style="justify-content:space-between"><span>' + esc(t.taluk) + '</span><span class="small muted">' + t.total + " farms · " + (t.Act || 0) + " act</span></div>" + stackBar(t) + "</div>"; }).join("") + legendStatus + "</div>" +
      '<div class="card"><div class="card-head"><div><h2>Recent workflow activity</h2></div><div class="right"><a class="btn ghost sm" href="#/workflow">View all</a></div></div>' +
      (acts.length ? acts.map(function (s) { return '<a href="#/alert/' + s.id + '" class="row" style="justify-content:space-between;text-decoration:none;color:inherit;padding:6px 0;border-bottom:1px solid var(--line-2)"><span><b>' + esc(s.title) + '</b><br><span class="small muted">' + esc(s.farm || "") + " · " + esc((s.why || [])[0] || "") + "</span></span>" + sp(s.status) + "</a>"; }).join("") : '<div class="empty">No activity yet.</div>') +
      "</div></div></div>";
    var fm = await farmMap(document.getElementById("t-map"), "health", document.getElementById("t-leg"));
    segBind(document.getElementById("t-layer"), fm.setMode);
  });

  // ---------------------------------------------------------------- Coverage & enrolment (X-14, X-15)

  C.register("coverage", async function (v) {
    var c = await api("GET", "/coverage");
    var labels = { surveyed: "Surveyed farmers", submitted: "Survey submitted", gps_point: "Has a GPS point", trusted_gps: "GPS point at the farm (not shared)",
      boundary_walked: "Boundary walked", valid_boundary: "Valid boundary (≥ 6 points, closed)", monitored: "Monitored by satellite" };
    var max = c.funnel[0].farms || 1;
    var tiers = {}; c.tiers.forEach(function (t) { tiers[t.tier] = t; });
    v.innerHTML = head("Know the land · coverage", "How much of the supply base can the satellite see?",
      "The satellite can only watch a farm it can locate. Follow each surveyed farmer from survey to zone-level monitoring, see the gaps, and send field teams to close them.",
      ["FR-SAT-01", "FR-GIS-03", "FR-GIS-04", "X-14", "X-15"],
      M.can("alerts:write") ? '<button class="btn primary" id="cov-bulk">Request boundary walks for top 5 villages</button>' : "") +
      help("Why mapping level matters", [["Zone-level (walked boundary)", "The LRP walks the orchard edge with GPS (at least 6 points). The satellite then reads every 10 m cell and can say where in the plot a problem is."],
        ["Plot-level (GPS point only)", "One GPS point; the platform draws a footprint from the declared area. Whole-farm health only."],
        ["Not monitored", "No usable location. Shared survey-office points count here until the farm is visited."],
        ["Boundary rule (FR-GIS-04)", "At least 6 vertices, closed (gaps up to 25 m auto-close), not crossing itself (small GPS jitter repaired)."]], true) +
      '<div class="grid g2"><div class="card"><div class="card-head"><div><h2>From survey to satellite monitoring</h2><p>How many surveyed farmers reached each step</p></div></div><div class="stack">' +
      c.funnel.map(function (f) { return '<div><div class="row" style="justify-content:space-between"><span>' + esc(labels[f.step] || f.step) + "</span><b>" + fn(f.farms) + '</b></div><div class="bar"><i style="width:' + (100 * f.farms / max) + '%"></i></div></div>'; }).join("") + "</div></div>" +
      '<div class="grid" style="align-content:start"><div class="grid g3">' + [["polygon", "Zone-level", "walked boundary"], ["pin", "Plot-level", "GPS point only"], ["none", "Not monitored", "no usable location"]].map(function (t) {
        var x = tiers[t[0]] || { farms: 0, acres: 0 }; return kpi(t[1], fn(x.farms), "farms", fn(x.acres, 0) + " acres · " + t[2]);
      }).join("") + '</div><div class="card"><div class="card-head"><div><h2>Data readiness queue</h2><p>Survey records to fix before the satellite can use them</p></div></div>' +
      table([{ h: "Check", v: function (r) { return esc(r.label); } }, { h: "Farms", num: true, v: function (r) { return fn(r.count); } },
        { h: "", v: function (r) { return M.can("alerts:write") && r.count ? '<button class="btn sm" data-dq="' + esc(r.check) + '">Send to data steward</button>' : ""; } }], c.readiness) +
      "</div></div></div>" +
      '<div class="card"><div class="card-head"><div><h2>Villages by mapping gap</h2><p>Most areca acres without zone-level monitoring first. Request a boundary walk to create an LRP task.</p></div>' +
      '<div class="right"><input id="cov-q" placeholder="Filter village or taluk" style="width:200px"></div></div><div id="cov-t"></div></div>';
    function vt() {
      var q = document.getElementById("cov-q").value.toLowerCase();
      var rows = c.villages.filter(function (r) { return !q || (r.village + " " + r.taluk).toLowerCase().indexOf(q) >= 0; }).slice(0, 60);
      document.getElementById("cov-t").innerHTML = table([{ h: "Village", v: function (r) { return "<b>" + esc(r.village) + "</b>"; } }, { h: "Taluk", v: function (r) { return esc(r.taluk); } },
        { h: "Farmers", num: true, v: function (r) { return r.farmers; } }, { h: "Areca acres", num: true, v: function (r) { return fn(r.acres, 1); } },
        { h: "GPS at farm", num: true, v: function (r) { return r.gps; } }, { h: "Walked boundary", num: true, v: function (r) { return r.walked; } },
        { h: "Acres not zone-monitored", num: true, v: function (r) { return fn(r.acres_not_zone, 1); } }, { h: "Main society", v: function (r) { return esc(r.main_society || "—"); } },
        { h: "", v: function (r) { return r.walk_requested ? pill("walk requested", "info") : M.can("alerts:write") && r.village !== "Village not recorded" ? '<button class="btn sm" data-walk="' + esc(r.village) + '">Request walk</button>' : ""; } }], rows);
      v.querySelectorAll("[data-walk]").forEach(function (b) { b.onclick = function () { requestWalks([b.dataset.walk]); }; });
    }
    async function requestWalks(villages) {
      var r = await api("POST", "/work-items", { item_type: "enrol", title: "Walk farm boundaries", advice: "Walk each farm's boundary in the field app (at least 6 points, finish near the start).",
        priority: "medium", area_names: villages, reason: "Village has areca acres without zone-level monitoring" });
      M.toast(r.created + " boundary-walk task(s) created on the workflow board"); C.route();
    }
    document.getElementById("cov-q").oninput = vt; vt();
    var bulk = document.getElementById("cov-bulk");
    if (bulk) bulk.onclick = function () { requestWalks(c.villages.filter(function (r) { return !r.walk_requested && r.village !== "Village not recorded"; }).slice(0, 5).map(function (r) { return r.village; })); };
    v.querySelectorAll("[data-dq]").forEach(function (b) { b.onclick = async function () {
      var chk = c.readiness.filter(function (r) { return r.check === b.dataset.dq; })[0];
      var r = await api("POST", "/work-items", { item_type: "dq", title: "Fix: " + chk.label, priority: "low", farm_ids: chk.farms.slice(0, 200).map(function (f) { return f.farm_id; }), reason: chk.label });
      M.toast(r.created + " data-fix items created (existing open ones skipped)"); C.route();
    }; });
  });

  // ---------------------------------------------------------------- Farmers & plots (explorer)

  C.register("farmers", async function (v) {
    var params = new URLSearchParams(location.hash.split("?")[1] || "");
    var recs = await api("GET", "/health" + qs({ programme: state.programme }));
    var taluks = Array.from(new Set(recs.map(function (r) { return r.taluk; }).filter(Boolean))).sort();
    v.innerHTML = head("Know the land · plot intelligence", "Farmers and their plots", "Pick a farmer to see what the satellite shows on the plot, alongside what the survey recorded.",
      ["FR-SAT-05", "FR-SAT-06", "FR-SAT-07", "FR-SAT-08", "FR-SAT-10", "FR-SAT-16"]) +
      '<div class="card"><div class="filters" style="margin-bottom:10px"><label class="field" style="width:240px"><span>Search</span><input id="fx-q" placeholder="Name, ID or village" value="' + esc(params.get("area") || "") + '"></label>' +
      '<label class="field"><span>Taluk</span><select id="fx-t"><option value="">All</option>' + taluks.map(function (t) { return "<option>" + esc(t) + "</option>"; }).join("") + "</select></label>" +
      '<label class="field"><span>Status</span><select id="fx-s"><option value="">All statuses</option><option>Act</option><option>Monitor</option><option>Healthy</option><option value="None">No signal / location check</option></select></label>' +
      '<label class="field"><span>Mapping</span><select id="fx-m"><option value="">Any</option><option value="polygon">Walked boundary</option><option value="pin">GPS point only</option></select></label>' +
      '<span class="small muted" id="fx-n" style="margin-left:auto"></span></div><div id="fx-l"></div></div>' +
      '<div class="note small">Only farms the satellite can locate are listed here. All 1,246 surveyed farmers, including those without a usable location, are in <a href="#/registry">Farm registry</a>.</div>';
    function draw() {
      var q = document.getElementById("fx-q").value.toLowerCase(), t = document.getElementById("fx-t").value, s = document.getElementById("fx-s").value, m = document.getElementById("fx-m").value;
      var rows = recs.filter(function (r) { return (!q || (r.external_id + " " + r.farmer + " " + r.village).toLowerCase().indexOf(q) >= 0) && (!t || r.taluk === t) && (!s || r.status === s) && (!m || r.tier === m); });
      document.getElementById("fx-n").textContent = rows.length + " of " + recs.length + " monitored farms";
      document.getElementById("fx-l").innerHTML = table([{ h: "Farmer", v: function (r) { return "<b>" + esc(r.farmer) + '</b><br><span class="mono small">' + esc(r.external_id) + "</span>"; } },
        { h: "Village · taluk", v: function (r) { return esc((r.village || "—") + " · " + (r.taluk || "—")); } }, { h: "Mapping", v: function (r) { return C.tierPill(r.tier); } },
        { h: "Status", v: function (r) { return sp(r.status) + (r.location_check ? " " + pill("verify location", "warn") : ""); } }, { h: "Issue", v: function (r) { return esc(r.issue || "—"); } },
        { h: "Risk", num: true, v: function (r) { return r.risk; } }, { h: "NDVI", num: true, v: function (r) { return num(r.values.NDVI); } },
        { h: "Last image", v: function (r) { return fd(r.obs_date) + (r.stale ? " " + pill("stale", "warn") : ""); } }], rows.slice(0, 300), function (r) { return 'data-go="#/plot/' + r.farm_id + '"'; });
      C.bindRowLinks(v);
    }
    ["fx-q"].forEach(function (id) { document.getElementById(id).oninput = draw; });
    ["fx-t", "fx-s", "fx-m"].forEach(function (id) { document.getElementById(id).onchange = draw; });
    draw();
  });

  // ---------------------------------------------------------------- Exception dashboard (FR-SAT-15)

  C.register("exceptions", async function (v) {
    var f = { taluk: "", society: "", issue: "", top: 30 };
    v.innerHTML = head("Monitor · exception dashboard · expert review", "Exception dashboard: where is crop risk building?",
      "Farms the satellite flags as unusual, ranked by how much they matter. Villages with several flagged farms form clusters one LRP visit can cover.",
      ["FR-SAT-15", "FR-SAT-09", "FR-SAT-07", "X-06", "X-12"], M.can("alerts:write") ? '<button class="btn primary" id="rk-send">Send top 5 to workflow</button>' : "") +
      help("How the risk score works", [["Risk score (0–100)", "45% how far from similar farms (anomaly), 20% how long it has lasted (persistence), 20% share of the plot affected (10 m cells), 15% how much areca it supplies (survey yield)."],
        ["z peers", "Standard deviations from similar farms on the same image. Below −1.5 is unusual; below −2 is serious."],
        ["Survey context", "×1.1 when the survey reported pest & disease (crop issues) or no irrigation (water issues)."],
        ["Cluster", "A village with 3 or more flagged farms (risk ≥ 35) for the same issue: plan one area-wide response."]]) +
      '<div id="rk-k" class="grid g4"></div><div class="card"><div class="filters"><label class="field"><span>Taluk</span><select id="rk-t"><option value="">All</option></select></label>' +
      '<label class="field"><span>Society</span><select id="rk-s"><option value="">All</option></select></label><label class="field"><span>Issue</span><select id="rk-i"><option value="">All</option></select></label>' +
      '<label class="field"><span>Show</span><select id="rk-n"><option>15</option><option selected>30</option><option>100</option></select></label></div></div>' +
      '<div class="grid g2"><div class="card"><div class="card-head"><div><h2>Risk map</h2><p>Flagged farms by risk; circles mark village clusters</p></div></div><div id="rk-map" class="map"></div></div>' +
      '<div class="grid" style="align-content:start"><div class="card"><div class="card-head"><div><h2>Village clusters</h2><p>Several flagged farms in one village for the same issue</p></div></div><div id="rk-c"></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>Areca supply at risk</h2><p>Quintals on farms with Act status, by society (survey yields)</p></div></div><div id="rk-sup"></div></div></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>Top flagged farms</h2><p>Latest usable image. Click a row to open the plot; "Send" creates a workflow item for agronomist review.</p></div></div><div id="rk-tab"></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>Crop verification</h2><p>Declared crop vs what the imagery shows. Basic canopy check now; full-year S1+S2 classifier is phase 2.</p></div><span class="pill info">FR-SAT-09</span></div><div id="rk-crop"></div></div>';
    var map = C.newMap(document.getElementById("rk-map")), layer = null, geo = await api("GET", "/map/farms?monitored_only=true"), gById = {};
    geo.features.forEach(function (g) { gById[g.properties.id] = L.geoJSON(g).getBounds().getCenter(); });
    var data;
    async function load() {
      data = await api("GET", "/exceptions" + qs({ programme: state.programme, taluk: f.taluk, society: f.society, issue: f.issue, top: f.top }));
      [["rk-t", data.taluks, f.taluk], ["rk-s", data.societies, f.society], ["rk-i", data.issues, f.issue]].forEach(function (x) {
        var el = document.getElementById(x[0]); if (el.options.length <= 1) { x[1].forEach(function (o) { el.add(new Option(o, o)); }); } el.value = x[2];
      });
      var k = data.kpis;
      document.getElementById("rk-k").innerHTML = kpi("Flagged farms", k.flagged, "", "Status Monitor or Act with a risk score") + kpi("Act this week", k.risk_60_plus, "", "Risk 60 or more") +
        kpi("Village clusters", k.clusters, "", "3+ flagged farms, same issue") + kpi("Areca supply at risk", fn(k.supply_at_risk_qtl), "quintals", "On Act farms, survey yields (X-12)");
      document.getElementById("rk-c").innerHTML = data.clusters.length ? table([{ h: "Village", v: function (c) { return "<b>" + esc(c.village) + "</b>"; } }, { h: "Issue", v: function (c) { return esc(c.issue); } },
        { h: "Farms", num: true, v: function (c) { return c.farms; } }, { h: "Mean risk", num: true, v: function (c) { return c.mean_risk; } }], data.clusters) : '<div class="empty">No clusters.</div>';
      var smax = Math.max.apply(null, [1].concat(data.supply_by_society.map(function (s) { return s.qtl; })));
      document.getElementById("rk-sup").innerHTML = data.supply_by_society.length ? data.supply_by_society.map(function (s) { return '<div style="margin-bottom:8px"><div class="row" style="justify-content:space-between"><span>' + esc(s.organisation) + "</span><b>" + fn(s.qtl) + ' qtl</b></div><div class="bar"><i style="width:' + (100 * s.qtl / smax) + '%;background:var(--crit)"></i></div></div>'; }).join("") : '<div class="empty">No farms in Act status.</div>';
      document.getElementById("rk-tab").innerHTML = table([{ h: "#", v: function (r) { return data.farms.indexOf(r) + 1; } },
        { h: "Farmer", v: function (r) { return "<b>" + esc(r.farmer) + '</b><br><span class="mono small">' + esc(r.external_id) + "</span>"; } },
        { h: "Village · taluk", v: function (r) { return esc((r.village || "—") + " · " + (r.taluk || "")); } }, { h: "Issue", v: function (r) { return esc(r.issue || "—"); } },
        { h: "Risk", num: true, v: function (r) { return '<b style="color:var(' + (r.risk >= 60 ? "--crit" : r.risk >= 35 ? "--warn" : "--ink") + ')">' + r.risk + "</b>"; } },
        { h: "NDVI", num: true, v: function (r) { return num(r.values.NDVI); } }, { h: "NDRE", num: true, v: function (r) { return num(r.values.NDRE); } },
        { h: "GNDVI", num: true, v: function (r) { return num(r.values.GNDVI); } }, { h: "NDMI", num: true, v: function (r) { return num(r.values.NDMI); } },
        { h: "z peers", num: true, v: function (r) { return z(r.issue_index ? r.z_peer[r.issue_index] : null); } },
        { h: "Area hit", num: true, v: function (r) { return r.area_hit_ha == null ? "—" : (r.area_hit_ha / 0.4047).toFixed(2) + " ac"; } },
        { h: "Survey signal", v: function (r) { return esc(r.survey_signal || "—"); } }, { h: "Data", v: function (r) { return r.data_age_days + " d" + (r.stale ? " " + pill("stale", "warn") : ""); } },
        { h: "Workflow", v: function (r) { return r.open_items.length ? sp(r.open_items[0].status) : M.can("alerts:write") ? '<button class="btn sm" data-send="' + r.farm_id + '">Send</button>' : ""; } }],
        data.farms, function (r) { return 'data-go="#/plot/' + r.farm_id + '"'; });
      C.bindRowLinks(v);
      v.querySelectorAll("[data-send]").forEach(function (b) { b.onclick = function (e) { e.stopPropagation(); send([Number(b.dataset.send)]); }; });
      document.getElementById("rk-crop").innerHTML = table([{ h: "Farmer", v: function (r) { return esc(r.farmer) + '<br><span class="mono small">' + esc(r.external_id) + "</span>"; } }, { h: "Village", v: function (r) { return esc(r.village || "—"); } },
        { h: "Declared in survey", v: function (r) { return esc(r.declared); } }, { h: "Seen in imagery", v: function (r) { return esc(r.observed); } }, { h: "Finding", v: function (r) { return pill(r.finding, "warn"); } }, { h: "Route to", v: function (r) { return esc(r.route); } }], data.crop_verification.slice(0, 30));
      if (layer) layer.remove();
      layer = L.layerGroup(data.farms.filter(function (r) { return gById[r.farm_id]; }).map(function (r) {
        return L.circleMarker(gById[r.farm_id], { radius: 7, color: "#fff", weight: 1, fillOpacity: .95, fillColor: col(r.risk >= 60 ? "--crit" : r.risk >= 35 ? "--warn" : "--info") })
          .bindPopup("<b>" + esc(r.farmer) + "</b><br>" + esc(r.issue || "") + " · risk " + r.risk + '<br><a href="#/plot/' + r.farm_id + '">Open plot →</a>');
      }).concat(data.clusters.map(function (c) {
        var pts = c.farm_ids.map(function (id) { return gById[id]; }).filter(Boolean); if (!pts.length) return null;
        var lat = pts.reduce(function (s, p) { return s + p.lat; }, 0) / pts.length, lng = pts.reduce(function (s, p) { return s + p.lng; }, 0) / pts.length;
        return L.circle([lat, lng], { radius: 900, color: col("--crit"), weight: 2, fill: false, dashArray: "6 6" }).bindTooltip(esc(c.village) + ": " + c.farms + " farms, " + esc(c.issue));
      }).filter(Boolean))).addTo(map);
      var pts = data.farms.map(function (r) { return gById[r.farm_id]; }).filter(Boolean);
      if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [30, 30], maxZoom: 13 });
    }
    async function send(ids) {
      var recs = data.farms.filter(function (r) { return ids.indexOf(r.farm_id) >= 0 && !r.open_items.length; });
      for (var i = 0; i < recs.length; i++) {
        await api("POST", "/work-items", { item_type: "dq", title: "Agronomist review: " + (recs[i].issue || "unusual signal"), priority: recs[i].risk >= 60 ? "high" : "medium",
          farm_ids: [recs[i].farm_id], reason: "Exception dashboard: risk " + recs[i].risk + ", " + (recs[i].issue || "") });
      }
      M.toast(recs.length + " sent to the workflow board"); load();
    }
    ["rk-t", "rk-s", "rk-i", "rk-n"].forEach(function (id) { document.getElementById(id).onchange = function () { f = { taluk: val("rk-t"), society: val("rk-s"), issue: val("rk-i"), top: Number(val("rk-n")) }; load(); }; });
    function val(id) { return document.getElementById(id).value; }
    var sb = document.getElementById("rk-send"); if (sb) sb.onclick = function () { send(data.farms.slice(0, 5).map(function (r) { return r.farm_id; })); };
    await load();
  });

  // ---------------------------------------------------------------- Command centre (FR-SAT-01/03/06/14, X-01)

  C.register("command", async function (v) {
    var o = await api("GET", "/overview" + qs({ programme: state.programme }));
    var lat = o.latency.filter(function (x) { return x.hours_to_action != null; });
    var medLat = lat.length ? lat.map(function (x) { return x.hours_to_action; }).sort(function (a, b) { return a - b; })[Math.floor(lat.length / 2)] : null;
    var ft = o.follow_through, ftLast = ft.length ? ft[ft.length - 1] : null;
    v.innerHTML = head("Monitor · agronomy lead daily view", "Crop health across the programme",
      "The programme-wide picture from the latest Sentinel-2 pass: farms observed, signals generated today and whether the 24-hour promise is kept.",
      ["FR-SAT-01", "FR-SAT-03", "FR-SAT-06", "FR-SAT-14", "X-01"], '<a class="btn" href="#/plot">Open plot intelligence</a><a class="btn primary" href="#/exceptions">Review exceptions</a>') +
      help("How to read this screen", [["Key numbers", "Farms observed, image-to-action time, data freshness, open actions, follow-through and farms needing action."],
        ["Map layers", "Health status, risk score, or data freshness (days since the last clear image)."], ["Health by society", "Statuses grouped by the farmer's society or FPO from the survey."],
        ["Latency and follow-through", "Latency: hours from an image being found to advice being generated. Follow-through: approved actions verified within their window."]]) +
      '<div class="grid g4">' + kpi("Farms observed", fn(o.observed_last_pass), "of " + fn(o.farms_monitored), "On the last usable pass, " + fd(o.last_pass)) +
      kpi("Image to action", medLat == null ? "—" : medLat, "hours median", "Promise: 24 hours (X-01)") + kpi("Data freshness", o.freshness_median_days == null ? "—" : o.freshness_median_days, "days median", Math.round(100 * (o.stale_share || 0)) + "% stale") +
      kpi("Open actions", fn(o.open_items), "", (ftLast && ftLast.share != null ? Math.round(ftLast.share * 100) + "% verified on time (" + ftLast.month + ")" : "Follow-through appears after field verification") + " · target 60%") + "</div>" +
      '<div class="grid g2"><div class="card"><div class="card-head"><div><h2>Farm map</h2><p>Click a dot to open its plot intelligence</p></div><div class="seg" id="cc-layer"><button class="on" data-v="health">Health status</button><button data-v="risk">Risk score</button><button data-v="fresh">Data freshness</button></div></div><div id="cc-map" class="map"></div><div id="cc-leg" style="margin-top:8px"></div></div>' +
      '<div class="grid" style="align-content:start"><div class="card"><div class="card-head"><div><h2>Health by society</h2><p>Share of monitored farms by status</p></div></div>' +
      o.by_organisation.map(function (t) { return '<div style="margin-bottom:10px"><div class="row" style="justify-content:space-between"><span>' + esc(t.organisation) + '</span><span class="small muted">' + t.total + "</span></div>" + stackBar(t) + "</div>"; }).join("") + "</div>" +
      '<div class="card"><div class="card-head"><div><h2>Latest signals</h2></div><div class="right"><a class="btn ghost sm" href="#/workflow">All actions</a></div></div>' +
      o.signals.slice(0, 8).map(function (s) { return '<a href="#/alert/' + s.id + '" class="row" style="justify-content:space-between;text-decoration:none;color:inherit;padding:5px 0;border-bottom:1px solid var(--line-2)"><span><span class="mono small">' + esc(s.rule_code) + "</span> " + esc(s.title) + '<br><span class="small muted">' + esc(s.farm || "") + " · image " + fd(s.obs_date) + "</span></span>" + pp(s.priority) + "</a>"; }).join("") + "</div></div></div>" +
      '<div class="grid g2"><div class="card"><div class="card-head"><div><h2>Image to action latency</h2><p>Hours from an image being found to advice, last 10 usable images. Promise: 24 h.</p></div></div><div style="height:240px"><canvas id="cc-lat"></canvas></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>Satellite action follow-through</h2><p>Approved crop actions verified within their window, by month. Target 60%.</p></div></div><div style="height:240px"><canvas id="cc-ft"></canvas></div></div></div>';
    var fm = await farmMap(document.getElementById("cc-map"), "health", document.getElementById("cc-leg"));
    segBind(document.getElementById("cc-layer"), fm.setMode);
    var mu = col("--muted"), ln = col("--line");
    C.addChart(new Chart(document.getElementById("cc-lat"), { type: "bar", data: { labels: o.latency.map(function (x) { return fd(x.acquired); }),
      datasets: [{ label: "Hours to action", data: o.latency.map(function (x) { return x.hours_to_action; }), backgroundColor: o.latency.map(function (x) { return x.within_24h ? col("--brand") : col("--crit"); }) }] },
      options: { maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { x: { ticks: { color: mu }, grid: { display: false } }, y: { ticks: { color: mu }, grid: { color: ln }, suggestedMax: 24 } } } }));
    C.addChart(new Chart(document.getElementById("cc-ft"), { type: "bar", data: { labels: ft.map(function (x) { return x.month; }),
      datasets: [{ label: "Verified on time", data: ft.map(function (x) { return x.share == null ? 0 : Math.round(x.share * 100); }), backgroundColor: col("--brand") }] },
      options: { maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { x: { ticks: { color: mu }, grid: { display: false } }, y: { min: 0, max: 100, ticks: { color: mu, callback: function (t) { return t + "%"; } }, grid: { color: ln } } } } }));
  });

  // ---------------------------------------------------------------- Plot intelligence

  var plotFarms; // picker list, kept until reload (sign in and out both reload the page)
  C.register("plot", async function (v, farmId) {
    if (!farmId) {
      var recs = await api("GET", "/health" + qs({ programme: state.programme }));
      var pick = recs.filter(function (r) { return r.tier === "polygon"; })[0] || recs[0];
      if (!pick) { v.innerHTML = '<div class="empty">No monitored farms.</div>'; return; }
      location.replace("#/plot/" + pick.farm_id); return;
    }
    var stateP = { index: "NDVI", date: null, mode: "zones", zoning: "grid", trend: "NDVI" };
    var farm = await api("GET", "/farms/" + farmId);
    var all = plotFarms || (plotFarms = await api("GET", "/plot-farms"));
    var dot = { full: "🟢", partial: "🟠", none: "🔴" }, label = function (r) { return dot[r.gis] + " " + r.farmer + " · " + r.external_id; };
    var me = all.filter(function (r) { return r.farm_id === farm.id; })[0], shown = me ? label(me) : farm.farmer + " · " + farm.external_id;
    var count = function (g) { return all.filter(function (r) { return r.gis === g; }).length; };
    document.getElementById("crumb").textContent = "Plot intelligence › " + farm.external_id;
    v.innerHTML = head("Monitor · orchard block · <span class='mono'>" + esc(farm.external_id) + "</span>", farm.farmer + " · " + (farm.crop || ""),
      esc(C.adminText(farm.admin)) + " · " + (farm.area_ha ? (farm.area_ha / 0.4047).toFixed(2) + " acres declared" : "") + " · " + esc(farm.monitor_tier === "polygon" ? "walked boundary" : farm.monitor_tier === "pin" ? "GPS point only (estimated footprint)" : "not monitored"),
      ["FR-SAT-05", "FR-SAT-06", "FR-SAT-07", "FR-SAT-08", "FR-SAT-10", "FR-SAT-16", "X-03", "X-04", "X-07"],
      '<div class="combo"><input id="pi-farm" role="combobox" aria-expanded="false" aria-controls="pi-list" aria-autocomplete="list" autocomplete="off" aria-label="Search farmer by name or ID" placeholder="Search farmer name or ID" value="' + esc(shown) + '">' +
      '<div id="pi-list" role="listbox" aria-label="Farmers by GIS data" hidden></div></div>' +
      '<button class="btn" id="pi-survey">Survey record</button>' + (M.can("farms:write") ? '<a class="btn" href="/field#edit=' + encodeURIComponent(farm.external_id) + '" target="_blank" rel="noopener">Re-walk boundary</a>' : "")) +
      '<div class="legend" style="margin-bottom:8px"><span>🟢 Full GIS boundary (' + count("full") + ')</span><span>🟠 GPS point or incomplete boundary (' + count("partial") + ')</span><span>🔴 No GIS coordinate (' + count("none") + ')</span></div>' +
      help("How to read this screen", [["Farmer labels", "The five plain labels the farmer sees, each with a status. The small line shows the index behind it and how far it is from similar farms."],
        ["Intra-plot map", "Each square is a real 10 m × 10 m Sentinel-2 cell. Zone status shows the problem type, Index value the raw number, Change what moved since the previous image."],
        ["Plot statistics", "Mean, min, max and SD across the plot's cells. z own vs this farm's past seasons (after one season); z peers vs similar farms on the same image."],
        ["Season trend", "One point per image; hollow = partly cloudy. Grey band = similar farms; diamonds = radar estimates. Weekly rainfall below."]]) +
      '<div id="pi-body"><div class="empty">Loading plot…</div></div>';
    var pick = document.getElementById("pi-farm"), list = document.getElementById("pi-list"), active = -1;
    var groups = [["full", "Full GIS boundary"], ["partial", "GPS point or incomplete boundary"], ["none", "No GIS coordinate"]];
    var opts = function () { return list.querySelectorAll("[role=option]"); };
    var close = function () { list.hidden = true; active = -1; pick.setAttribute("aria-expanded", "false"); pick.removeAttribute("aria-activedescendant"); };
    var open = function (q) {
      q = q.trim().toLowerCase();
      var html = groups.map(function (g) {
        var rows = all.filter(function (r) { return r.gis === g[0] && (r.farmer + " · " + r.external_id).toLowerCase().indexOf(q) >= 0; });
        return rows.length ? '<div role="group" aria-label="' + g[1] + '"><div class="combo-head">' + dot[g[0]] + " " + g[1] + " (" + rows.length + ")</div>" +
          rows.slice(0, 50).map(function (r) { return '<div role="option" id="pi-o' + r.farm_id + '" data-id="' + r.farm_id + '"' + (r.farm_id === farm.id ? ' aria-current="true"' : "") + ">" + esc(r.farmer + " · " + r.external_id) + "</div>"; }).join("") +
          (rows.length > 50 ? '<div class="combo-more">' + (rows.length - 50) + " more. Type a name or ID to find them.</div>" : "") + "</div>" : "";
      }).join("");
      list.innerHTML = html || '<div class="combo-head">No farmer found with that name or ID.</div>';
      list.hidden = false; list.scrollTop = 0; active = -1; pick.setAttribute("aria-expanded", "true"); pick.removeAttribute("aria-activedescendant");
    };
    var choose = function (el) { close(); pick.blur(); location.hash = "#/plot/" + el.getAttribute("data-id"); };
    pick.onfocus = pick.onclick = function () { pick.select(); if (list.hidden) open(""); };
    pick.oninput = function () { open(pick.value); };
    pick.onblur = function () { close(); pick.value = shown; };
    pick.onkeydown = function (e) {
      if (e.key === "Escape") { close(); pick.value = shown; return; }
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp" && e.key !== "Enter") return;
      e.preventDefault();
      if (list.hidden) { open(""); return; }
      var o = opts(); if (!o.length) return;
      if (e.key === "Enter") { if (active >= 0) choose(o[active]); else if (o.length === 1) choose(o[0]); return; }
      if (active >= 0) o[active].removeAttribute("aria-selected");
      active = (active + (e.key === "ArrowDown" ? 1 : active < 0 ? 0 : -1) + o.length) % o.length;
      o[active].setAttribute("aria-selected", "true"); pick.setAttribute("aria-activedescendant", o[active].id); o[active].scrollIntoView({ block: "nearest" });
    };
    list.onmousedown = function (e) { e.preventDefault(); var o = e.target.closest("[role=option]"); if (o) choose(o); };
    document.getElementById("pi-survey").onclick = function () {
      var a = farm.attrs || {}, yn = function (x) { return x ? "Yes" : "No"; };
      var rows = [["Farmer", farm.farmer], ["Farmer ID", farm.external_id], ["Gender / age", [farm.farmer_gender, farm.farmer_age].filter(Boolean).join(" / ") || "—"], ["Society", farm.society || "—"],
        ["Village / taluk / district", C.adminText(farm.admin) || "—"], ["Crop", farm.crop || "—"], ["Declared area", farm.area_ha ? (farm.area_ha / 0.4047).toFixed(2) + " acres" : "—"],
        ["Trees (plants)", farm.plants != null ? fn(farm.plants) : "—"], ["Intercrops", (farm.intercrops || []).join(", ") || "None"], ["Irrigation", farm.irrigation_source || "None recorded"],
        ["Soil tested", yn(a.soil_tested)], ["Insured", yn(a.insured)], ["KCC", yn(a.kcc)], ["Credit", yn(a.credit)], ["PM-Kisan", yn(a.pm_kisan)],
        ["Sells", { P: "Processed areca", R: "Raw areca" }[a.sale_type] || a.sale_type || "—"], ["Channel", a.channel || "—"], ["Yield", a.yield_qtl != null ? a.yield_qtl + " quintals" : "—"],
        ["Challenges", (a.challenges || []).join(", ") || "—"], ["Survey status", farm.survey_status === "submitted" ? "Complete" : "Incomplete (revisit)"],
        ["Monitoring", farm.monitor_tier === "polygon" ? "Walked boundary" : farm.monitor_tier === "pin" ? "GPS point only" : "Not monitored"], ["GPS quality", farm.gps_quality || "—"]];
      M.modal("<h2>Survey record · " + esc(farm.farmer) + '</h2><dl class="kv">' + rows.map(function (r) { return "<dt>" + esc(r[0]) + "</dt><dd>" + esc(r[1]) + "</dd>"; }).join("") + "</dl>" +
        '<div class="row" style="justify-content:flex-end;gap:8px;margin-top:12px"><button class="btn primary" data-close>Close</button></div>');
    };
    var body = document.getElementById("pi-body"), map = null, gridLayer = null, boundaryLayer = null, pi = null;

    async function load() {
      if (farm.monitor_tier === "none") { body.innerHTML = '<div class="empty">No satellite data for this farm: it has no usable GIS location. The survey record is still available. A boundary walk is needed.</div>'; return; }
      pi = await api("GET", "/farms/" + farmId + "/plot" + qs({ date: stateP.date, index: stateP.index }));
      if (!map) render();
      paint();
    }
    function render() {
      var h = pi.health;
      body.innerHTML = (h && h.location_check ? '<div class="note warn">Clear images show no crop canopy at this mapped location (median NDVI ' + num(h.canopy_ndvi) + "). Crop signals are paused until the location is verified (R-DQ-02).</div>" : "") +
        (pi.estimated_footprint ? '<div class="note">GPS point only: the satellite reads an estimated footprint from the declared area. <b>Request a boundary walk</b> for true zone-level detail.</div>' : "") +
        '<div class="labels5">' + (pi.labels || []).map(function (l) {
          var val = l.index === "FVC" && l.value != null ? Math.round(l.value * 100) + "%" : num(l.value);
          return '<div class="ltile"><div class="top"><span class="nm">' + esc(l.label) + "</span>" + (l.status ? sp(l.status) : pill("no signal")) + '</div><span class="val">' + val + '</span><span class="mean">' + esc(l.meaning) + " · " + l.index + " · vs similar farms " + (l.z == null ? "—" : (l.z > 0 ? "+" : "") + l.z.toFixed(1) + " SD") + "</span></div>";
        }).join("") + "</div>" +
        '<div class="grid g2"><div class="card"><div class="card-head"><div><h2>Intra-plot map · 10 m grid</h2><p id="pi-sub"></p></div>' +
        '<div class="seg" id="pi-mode"><button class="on" data-v="zones">Zone status</button><button data-v="index">Index value</button><button data-v="change">Change since last image</button></div></div>' +
        '<div class="filters" style="margin-bottom:8px"><div class="seg" id="pi-idx">' + ["NDVI", "NDRE", "GNDVI", "NDMI", "NDWI", "FVC"].map(function (i) { return '<button data-v="' + i + '"' + (i === stateP.index ? ' class="on"' : "") + ">" + i + "</button>"; }).join("") + "</div>" +
        '<select id="pi-date" style="width:auto"></select><div class="seg" id="pi-zon"><button class="on" data-v="grid">Fixed 10 m grid</button><button data-v="mz">Management zones</button></div></div>' +
        '<div id="pi-map" class="map" style="height:420px"></div><div id="pi-leg" class="legend" style="margin-top:8px"></div></div>' +
        '<div class="grid" style="align-content:start"><div class="card"><div class="card-head"><div><h2>Plot statistics</h2><p id="pi-st-sub"></p></div></div><div id="pi-st"></div></div>' +
        '<div class="card"><div class="card-head"><div><h2>Harvest readiness</h2></div><span class="pill info">FR-SAT-10</span></div><div id="pi-hv"></div></div></div></div>' +
        '<div class="card"><div class="card-head"><div><h2>Season trend · <span id="pi-tr-i">NDVI</span></h2><p>One point per image. Grey band: similar farms (±1 SD). Diamonds: radar estimates (FR-SAT-04). Bars: weekly rainfall.</p></div>' +
        '<div class="seg" id="pi-tr">' + ["NDVI", "NDRE", "GNDVI", "NDMI", "NDWI"].map(function (i) { return '<button data-v="' + i + '"' + (i === "NDVI" ? ' class="on"' : "") + ">" + i + "</button>"; }).join("") + '</div></div><div style="height:320px"><canvas id="pi-chart"></canvas></div><div class="small muted" id="pi-tr-note"></div></div>' +
        '<div class="grid g2"><div class="card"><div class="card-head"><div><h2>Zones</h2><p>Zone status on the selected image, where it sits and the signal behind it</p></div></div><div id="pi-z"></div></div>' +
        '<div class="card"><div class="card-head"><div><h2>Detected patterns</h2><p>Sudden drops, persistent low zones and stalled growth this season</p></div></div><div id="pi-p"></div></div></div>';
      map = C.newMap(document.getElementById("pi-map"));
      segBind(document.getElementById("pi-mode"), function (m) { stateP.mode = m; paint(); });
      segBind(document.getElementById("pi-zon"), function (m) { stateP.zoning = m; paint(); });
      segBind(document.getElementById("pi-idx"), function (i) { stateP.index = i; load(); });
      segBind(document.getElementById("pi-tr"), function (i) { stateP.trend = i; trend(); });
      document.getElementById("pi-date").onchange = function (e) { stateP.date = e.target.value; load(); };
      if (farm.boundary || farm.monitor_geom) {
        boundaryLayer = L.geoJSON(farm.boundary || farm.monitor_geom, { style: { color: "#fff", weight: 2, fill: false, dashArray: farm.boundary ? null : "5 5" } }).addTo(map);
        map.fitBounds(boundaryLayer.getBounds(), { padding: [30, 30], maxZoom: 18 });
      }
      trend();
    }
    function ramp(t) { // red -> yellow -> green
      t = Math.max(0, Math.min(1, t));
      var r = t < .5 ? 215 : Math.round(215 - (t - .5) * 2 * 170), g = t < .5 ? Math.round(60 + t * 2 * 150) : 210 - Math.round((t - .5) * 40);
      return "rgb(" + r + "," + g + ",60)";
    }
    function paint() {
      var sel = document.getElementById("pi-date");
      sel.innerHTML = pi.dates.slice().reverse().map(function (d) { return '<option value="' + d + '"' + (d === pi.obs_date ? " selected" : "") + ">Image " + fd(d) + "</option>"; }).join("");
      document.getElementById("pi-sub").textContent = pi.obs_date ? "Sentinel-2 image " + fd(pi.obs_date) + (pi.grid && pi.grid.properties.prev_date ? " · compared with " + fd(pi.grid.properties.prev_date) : "") + (pi.grid && !pi.grid.properties.peer_reference ? " · zones vs this plot (no peer cohort on this date)" : "") : "No usable image yet";
      if (gridLayer) gridLayer.remove();
      var leg = document.getElementById("pi-leg");
      if (stateP.zoning === "mz" && pi.management_zones) {
        var mzc = { "Low vigour": "#D9622B", "Medium vigour": "#E0C341", "High vigour": "#2E9E62", "Lower vigour": "#D9622B", "Higher vigour": "#2E9E62" };
        gridLayer = L.geoJSON(pi.management_zones, { style: function (f) { return { color: "#0000", weight: 0, fillColor: mzc[f.properties.zone], fillOpacity: .75 }; },
          onEachFeature: function (f, l) { l.bindTooltip(esc(f.properties.zone) + " · mean NDVI " + f.properties.mean_ndvi); } }).addTo(map);
        leg.innerHTML = pi.management_zones.zones.map(function (zn) { return '<span><i class="sw" style="background:' + mzc[zn.zone] + '"></i>' + zn.zone + " (" + zn.cells + " cells, NDVI " + zn.mean_ndvi + ")</span>"; }).join("") + "<span>Season-long NDVI level per cell</span>";
      } else if (pi.grid) {
        var vals = pi.grid.features.map(function (f) { return f.properties.value; }).filter(function (x) { return x != null; });
        var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
        gridLayer = L.geoJSON(pi.grid, { style: function (f) {
          var p = f.properties, c;
          if (stateP.mode === "zones") c = ZONE_COLOR[p.status];
          else if (stateP.mode === "index") c = p.value == null ? "#9A93A6" : ramp(stateP.index === "NDWI" ? 1 - (p.value - lo) / ((hi - lo) || 1) : (p.value - lo) / ((hi - lo) || 1));
          else c = p.change == null ? "#9A93A6" : p.change < -0.02 ? (p.change < -0.06 ? "#B3261E" : "#E27A6E") : p.change > 0.02 ? (p.change > 0.06 ? "#1E7F4F" : "#73C49A") : "#CFCAD8";
          return { color: "#0000", weight: 0, fillColor: c, fillOpacity: .78 };
        }, onEachFeature: function (f, l) { var p = f.properties; l.bindTooltip(ZONE_LABEL[p.status] + "<br>" + stateP.index + " " + num(p.value, 3) + (p.change != null ? "<br>change " + (p.change > 0 ? "+" : "") + p.change.toFixed(3) : "")); } }).addTo(map);
        leg.innerHTML = stateP.mode === "zones" ? Object.keys(ZONE_COLOR).map(function (k) { return '<span><i class="sw" style="background:' + ZONE_COLOR[k] + '"></i>' + ZONE_LABEL[k] + "</span>"; }).join("") :
          stateP.mode === "index" ? '<span><i class="sw" style="background:' + ramp(0) + '"></i>' + num(lo, 2) + '</span><span><i class="sw" style="background:' + ramp(.5) + '"></i>mid</span><span><i class="sw" style="background:' + ramp(1) + '"></i>' + num(hi, 2) + "</span><span>" + stateP.index + " on this image</span>" :
          '<span><i class="sw" style="background:#B3261E"></i>Fell &gt; 0.06</span><span><i class="sw" style="background:#E27A6E"></i>Fell</span><span><i class="sw" style="background:#CFCAD8"></i>About the same</span><span><i class="sw" style="background:#73C49A"></i>Rose</span><span><i class="sw" style="background:#1E7F4F"></i>Rose &gt; 0.06</span>';
      }
      if (boundaryLayer) boundaryLayer.bringToFront();
      document.getElementById("pi-st-sub").textContent = pi.obs_date ? "Across the plot's 10 m cells on " + fd(pi.obs_date) : "";
      document.getElementById("pi-st").innerHTML = table([{ h: "Index", v: function (r) { return "<b>" + r.index + "</b>"; } }, { h: "Mean", num: true, v: function (r) { return num(r.mean, 3); } },
        { h: "Min", num: true, v: function (r) { return num(r.min, 3); } }, { h: "Max", num: true, v: function (r) { return num(r.max, 3); } }, { h: "SD", num: true, v: function (r) { return num(r.sd, 3); } },
        { h: "z own", num: true, v: function (r) { return z(r.z_own); } }, { h: "z peers", num: true, v: function (r) { return z(r.z_peer); } }], pi.stats || []) +
        '<div class="small muted" style="margin-top:6px">z own appears after one full season of images. Red = beyond ±1.5.</div>';
      document.getElementById("pi-hv").innerHTML = '<p style="margin:0">' + esc(pi.harvest.proxy_signal) + '</p><p class="small muted">' + esc(pi.harvest.model) + "</p>" + (pi.harvest.proxy_alert_id ? '<a class="btn sm" href="#/alert/' + pi.harvest.proxy_alert_id + '">Open harvest action</a>' : "");
      document.getElementById("pi-z").innerHTML = table([{ h: "Zone", v: function (r) { return '<i class="sw" style="background:' + ZONE_COLOR[r.status] + '"></i>' + ZONE_LABEL[r.status]; } },
        { h: "Where", v: function (r) { return esc(r.where); } }, { h: "Area", num: true, v: function (r) { return r.area_ha.toFixed(2) + " ha"; } }, { h: "Signal", v: function (r) { return esc(r.signal); } }], pi.zones || []);
      document.getElementById("pi-p").innerHTML = (pi.patterns || []).length ? pi.patterns.map(function (p) { return '<div style="padding:6px 0;border-bottom:1px solid var(--line-2)"><b>' + esc(p.pattern) + '</b> <span class="small muted">' + fd(p.when) + "</span><br>" + esc(p.detail) + "</div>"; }).join("") : '<div class="empty">No unusual patterns this season.</div>';
    }
    async function trend() {
      var t = await api("GET", "/farms/" + farmId + "/trend?index=" + stateP.trend);
      document.getElementById("pi-tr-i").textContent = stateP.trend;
      var labels = Array.from(new Set(t.points.map(function (p) { return p.date; }).concat(t.peer_band.map(function (p) { return p.date; })).concat(((t.radar || {}).points || []).map(function (p) { return p.date; })))).sort();
      function at(arr, key) { var m = {}; arr.forEach(function (p) { m[p.date] = p[key]; }); return labels.map(function (d) { return m[d] == null ? null : m[d]; }); }
      var brand = col("--brand"), mu = col("--muted"), ln = col("--line");
      var ds = [{ type: "line", label: "Similar farms (−1 SD)", data: at(t.peer_band, "low"), borderColor: "transparent", pointRadius: 0, spanGaps: true },
        { type: "line", label: "Similar farms band", data: at(t.peer_band, "high"), borderColor: "transparent", backgroundColor: "rgba(140,130,160,.18)", fill: "-1", pointRadius: 0, spanGaps: true },
        { type: "line", label: stateP.trend + " (this farm)", data: at(t.points, "value"), borderColor: brand, backgroundColor: brand, spanGaps: true, borderWidth: 2,
          pointRadius: 4, pointBackgroundColor: labels.map(function (d) { var p = t.points.filter(function (x) { return x.date === d; })[0]; return p && p.quality !== "clear" ? "#fff" : brand; }) }];
      if (t.radar && t.radar.points && t.radar.points.length) ds.push({ type: "line", label: "Radar estimate", data: at(t.radar.points, "value"), showLine: false, pointStyle: "rectRot", pointRadius: 6, borderColor: col("--info"), backgroundColor: col("--info") });
      C.addChart(new Chart(document.getElementById("pi-chart"), { data: { labels: labels.map(function (d) { return d.slice(5); }), datasets: ds },
        options: { maintainAspectRatio: false, plugins: { legend: { labels: { color: mu, filter: function (i) { return i.text !== "Similar farms (−1 SD)"; } } } },
          scales: { x: { ticks: { color: mu, maxTicksLimit: 10 }, grid: { color: ln } }, y: { ticks: { color: mu }, grid: { color: ln } } } } }));
      var rain = t.weekly_rain.map(function (w) { return w.week.slice(5) + ": " + w.rain_mm + " mm"; }).slice(-10).join(" · ");
      document.getElementById("pi-tr-note").innerHTML = "Weekly rainfall (NASA POWER): " + esc(rain || "—") + (t.radar ? "<br>" + esc(t.radar.note || "") + (t.radar.model ? " · calibrated on " + t.radar.model.pairs + " radar–optical pairs, R² " + t.radar.model.r2 : "") : "") + (t.own_normal_note ? "<br>" + esc(t.own_normal_note) : "");
    }
    await load();
  });

  // ---------------------------------------------------------------- Data pull (admin): fetch imagery on demand
  C.register("datapull", async function (v) {
    var regs = await api("GET", "/regions"), timer = null, alive = true;
    var COL = { "sentinel-2-l2a": "Sentinel-2 optical (10 m)", "sentinel-1-rtc": "Sentinel-1 radar" };
    function iso(d) { return d.toISOString().slice(0, 10); }
    var today = new Date();
    v.innerHTML = head("Monitor · imagery pipeline · admin", "Pull satellite data",
      "Plan, start and track imagery pulls. Each pull is recorded with who asked and why, split into small parts that retry on their own, and traced through to the images and farm values it produced. The scheduler runs a catch-up pull every 6 hours.",
      ["FR-SAT-01", "FR-SAT-02"], '<button class="btn sm" id="dp-refresh">Refresh</button>') +
      '<div class="card"><div class="card-head"><div><h2>Data freshness</h2><p>How far each satellite archive has been searched for each region, with no gaps. Target: searched up to the last 7 days.</p></div></div><div id="dp-fresh"></div></div>' +
      '<div id="dp-now" role="status" aria-live="polite"></div>' +
      '<div class="card"><div class="card-head"><div><h2>1. Plan a pull</h2><p>Choose what to fetch, check the plan, then start it. Large windows are split into 15-day parts that run and retry on their own. Images already held are never fetched twice.</p></div></div>' +
      '<div class="chips" id="dp-mode" style="margin-bottom:10px"><button class="chip on" data-m="incremental">Catch up since last search</button><button class="chip" data-m="range">Choose dates</button></div>' +
      '<div class="grid g4"><label class="field"><span>Satellite</span><select id="dp-col"><option value="sentinel-2-l2a">' + COL["sentinel-2-l2a"] + '</option><option value="sentinel-1-rtc">' + COL["sentinel-1-rtc"] + "</option></select></label>" +
      '<label class="field"><span>Region</span><select id="dp-reg"><option value="">All enabled regions</option>' + regs.map(function (r) { return '<option value="' + esc(r.code) + '">' + esc(r.name) + "</option>"; }).join("") + "</select></label>" +
      '<label class="field dp-range" hidden><span>From</span><input type="date" id="dp-s" value="' + iso(new Date(today - 30 * 864e5)) + '"></label>' +
      '<label class="field dp-range" hidden><span>To</span><input type="date" id="dp-e" max="' + iso(today) + '" value="' + iso(today) + '"></label></div>' +
      '<div class="row dp-range" hidden style="margin-top:8px;flex-wrap:wrap;gap:8px"><span class="small muted">Quick range:</span>' +
      '<button class="btn sm" data-days="30">Last 30 days</button><button class="btn sm" data-days="90">Last 90 days</button><button class="btn sm" data-days="180">Last 6 months</button><button class="btn sm" data-days="365">Last year</button></div>' +
      '<details style="margin-top:10px"><summary class="small">Advanced options</summary><div class="grid g3" style="margin-top:8px">' +
      '<label class="field"><span>Cloud limit % (blank = region setting)</span><input type="number" id="dp-cloud" min="0" max="100" placeholder="e.g. 60"></label>' +
      '<label class="row small"><input type="checkbox" id="dp-auto" checked style="width:auto;min-height:0"> Process new images automatically</label>' +
      '<label class="row small"><input type="checkbox" id="dp-evalafter" checked style="width:auto;min-height:0"> Run rules when the pull finishes (last 30 days only)</label></div></details>' +
      '<label class="field" style="margin-top:10px"><span>Reason (kept in the audit trail)</span><input id="dp-reason" maxlength="500" placeholder="e.g. Re-fetch after heavy rain in Sagar"></label>' +
      '<div class="row" style="margin-top:10px;gap:8px"><span style="flex:1"></span><button class="btn" id="dp-preview">Check plan</button><button class="btn primary" id="dp-pull" disabled>Start pull</button></div>' +
      '<div id="dp-plan" style="margin-top:10px"></div><div class="small muted" id="dp-msg" style="margin-top:8px"></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>2. Pulls</h2><p>Every pull, by a person or the scheduler: who asked, why, and how far it has got. Open one to see each part and the images it found.</p></div>' +
      '<div class="right"><select id="dp-filter" class="sm"><option value="">All</option><option value="active">Active</option><option value="partial">Needs attention</option><option value="manual">By hand</option><option value="schedule">By schedule</option></select></div></div><div id="dp-pulls"></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>Live: how the data is being fetched</h2><p>Each box is one stage of the pipeline. A moving line means work is flowing into that stage right now.</p></div><div class="right small muted" id="dp-live-at"></div></div>' +
      '<div id="dp-flow" style="overflow-x:auto"></div><h3 style="margin:14px 0 6px;font-size:13px">Latest job events</h3><div id="dp-feed"></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>3. Process and evaluate</h2><p>Processing turns each fetched image into per-farm values and 10 m grids. Rules then run on recent images only (last 30 days).</p></div></div>' +
      '<div id="dp-kpis"></div><div class="row" style="gap:8px;flex-wrap:wrap;margin-top:10px"><button class="btn" id="dp-proc">Process pending images</button><button class="btn" id="dp-eval">Run rules now</button><button class="btn" id="dp-base">Rebuild own-normal baselines</button><button class="btn" id="dp-wx">Fetch weather</button></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>What has been fetched</h2><p>By satellite: first and latest image date, when data was last fetched, and how many images are processed.</p></div></div><div id="dp-col-t"></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>Coverage by month</h2><p>Images fetched and processed for each month.</p></div></div><div id="dp-month"></div></div>';

    function msg(t, bad) { var e = document.getElementById("dp-msg"); if (e) { e.textContent = t; e.className = "small " + (bad ? "crit" : "muted"); } }
    function bar(n, tot) { var pc = tot ? Math.round(100 * n / tot) : 0; return '<div style="display:flex;align-items:center;gap:6px"><div style="flex:1;height:6px;background:var(--line);border-radius:3px;min-width:60px"><div style="width:' + pc + '%;height:6px;background:var(--good);border-radius:3px"></div></div><span class="small">' + pc + "%</span></div>"; }

    var STAGE = [
      { k: "pull_chunk", name: "Search archives", line: "public archives, no login" },
      { k: "process_scene", name: "Process images", line: "cloud mask, farm values, 10 m grids" },
      { k: "evaluate_rules", name: "Run rules", line: "recent images, live rule set" },
    ];
    var KIND = { pull_chunk: "Search", ingest_scenes: "Search", process_scene: "Process image", evaluate_rules: "Rules", backfill_farm: "Backfill farm", fetch_weather: "Weather" };
    function stageState(j) { return j.running ? "running" : j.queued ? "waiting" : j.last === "dead" ? "failed" : "idle"; }
    function drawFlow(d) {
      var st = d.stages, W = 176, H = 92, y = 40, xs = [16, 248, 480], end = 712;
      var col = { running: "var(--info)", waiting: "var(--warn)", failed: "var(--crit)", idle: "var(--line)" };
      var label = { running: "Running", waiting: "Waiting", failed: "Last run failed", idle: "Idle" };
      var node = function (s, i) {
        var j = st[s.k], state = stageState(j), x = xs[i], c = col[state];
        return '<g><rect x="' + x + '" y="' + y + '" width="' + W + '" height="' + H + '" rx="10" fill="var(--surface)" stroke="' + c + '" stroke-width="' + (state === "idle" ? 1.25 : 2.5) + '">' +
          (state === "running" ? '<animate attributeName="stroke-opacity" values="1;0.3;1" dur="1.4s" repeatCount="indefinite"/>' : "") + "</rect>" +
          '<text x="' + (x + 12) + '" y="' + (y + 22) + '" font-size="13" font-weight="600" fill="var(--ink)">' + esc(s.name) + "</text>" +
          '<text x="' + (x + 12) + '" y="' + (y + 38) + '" font-size="10.5" fill="var(--muted)">' + esc(s.line) + "</text>" +
          '<circle cx="' + (x + 16) + '" cy="' + (y + 58) + '" r="5" fill="' + (state === "idle" ? "var(--muted)" : c) + '">' + (state === "running" ? '<animate attributeName="r" values="4;7;4" dur="1.2s" repeatCount="indefinite"/>' : "") + "</circle>" +
          '<text x="' + (x + 28) + '" y="' + (y + 62) + '" font-size="12" font-weight="600" fill="var(--ink)">' + label[state] + (j.running ? " (" + j.running + ")" : "") + (j.failed_24h && state !== "failed" ? ' <tspan font-weight="400" fill="var(--crit)">· ' + j.failed_24h + " failed (24 h)</tspan>" : "") + "</text>" +
          '<text x="' + (x + 12) + '" y="' + (y + 80) + '" font-size="11" fill="var(--ink-2)">' + j.queued + " waiting · " + j.done_1h + " done in last hour</text></g>";
      };
      var link = function (x1, x2, live) {
        return '<line x1="' + x1 + '" y1="' + (y + H / 2) + '" x2="' + (x2 - 6) + '" y2="' + (y + H / 2) + '" stroke="' + (live ? "var(--info)" : "var(--line)") + '" stroke-width="' + (live ? 3 : 1.5) + '"' + (live ? ' stroke-dasharray="6 6"><animate attributeName="stroke-dashoffset" values="12;0" dur="0.6s" repeatCount="indefinite"/></line>' : "/>") +
          '<path d="M' + (x2 - 8) + " " + (y + H / 2 - 5) + "L" + x2 + " " + (y + H / 2) + "L" + (x2 - 8) + " " + (y + H / 2 + 5) + 'z" fill="' + (live ? "var(--info)" : "var(--muted)") + '"/>';
      };
      var busy = function (k) { return st[k].queued + st[k].running > 0; };
      var wx = st.fetch_weather, bf = st.backfill_farm;
      var side = function (x, name, j) { var state = stageState(j); return '<g><rect x="' + x + '" y="' + (y + H + 34) + '" width="' + (W + 40) + '" height="40" rx="8" fill="none" stroke="' + col[state] + '" stroke-width="' + (state === "idle" ? 1 : 2) + '"/><text x="' + (x + 12) + '" y="' + (y + H + 58) + '" font-size="12" fill="var(--ink)"><tspan font-weight="600">' + name + "</tspan> · " + label[state] + (j.queued ? ", " + j.queued + " waiting" : "") + "</text></g>"; };
      document.getElementById("dp-flow").innerHTML = '<svg viewBox="0 0 900 ' + (y + H + 90) + '" style="min-width:720px;width:100%" role="img" aria-label="Live pipeline">' +
        '<text x="16" y="24" font-size="12" fill="var(--muted)">Images found → processed into farm values → rules → board items</text>' +
        link(xs[0] + W, xs[1], busy("process_scene")) + link(xs[1] + W, xs[2], busy("evaluate_rules")) + link(xs[2] + W, end, false) +
        STAGE.map(node).join("") +
        '<g><rect x="' + end + '" y="' + y + '" width="172" height="' + H + '" rx="10" fill="var(--brand-soft)" stroke="var(--brand)" stroke-width="1.25"/><text x="' + (end + 12) + '" y="' + (y + 22) + '" font-size="13" font-weight="600" fill="var(--ink)">Workflow board</text><text x="' + (end + 12) + '" y="' + (y + 42) + '" font-size="11" fill="var(--ink-2)">new crop actions for</text><text x="' + (end + 12) + '" y="' + (y + 58) + '" font-size="11" fill="var(--ink-2)">agronomist and LRPs</text></g>' +
        '<line x1="' + (xs[1] + W / 2) + '" y1="' + (y + H + 34) + '" x2="' + (xs[1] + W / 2) + '" y2="' + (y + H + 4) + '" stroke="var(--line)" stroke-width="1.5"/>' +
        '<line x1="' + (xs[2] + W / 2) + '" y1="' + (y + H + 34) + '" x2="' + (xs[2] + W / 2) + '" y2="' + (y + H + 4) + '" stroke="var(--line)" stroke-width="1.5"/>' +
        side(xs[1], "Backfill new farms", bf) + side(xs[2], "Weather (NASA POWER)", wx) + "</svg>";
      document.getElementById("dp-live-at").innerHTML = '<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--good);margin-right:6px"></span>Live · updated ' + new Date().toLocaleTimeString();
    }
    function eventText(j) {
      var r = j.result || {}, p = j.payload || {};
      if (j.error) return j.error;
      if (j.kind === "pull_chunk") return "Pull #" + j.pull_id + " · " + (p.region || "") + " " + p.start + " to " + p.end + (r.found != null ? ": " + r.found + " found, " + r.new + " new" : "") + (r.skipped ? ": " + r.skipped : "");
      if (j.kind === "ingest_scenes") return (p.collection === "sentinel-1-rtc" ? "Sentinel-1" : "Sentinel-2") + (p.start ? " " + p.start + " to " + (p.end || "today") : " last 10 days") + (r.new != null ? ": " + r.new + " new images" : "");
      if (j.kind === "process_scene") return "Image #" + (p.scene_id || "") + (r.obs_date ? " of " + r.obs_date : "") + (r.farms != null ? ": " + r.farms + " farms, " + (r.usable || 0) + " usable" : "");
      if (j.kind === "evaluate_rules") return r.skipped ? "skipped: " + r.skipped : "As of " + (p.as_of || "today") + (r.runs ? ": " + r.runs.reduce(function (a, x) { return a + (x.farms || 0); }, 0) + " farms checked" : "");
      if (j.kind === "backfill_farm") return "Farm #" + (p.farm_id || "") + (r.farms != null ? ": history filled" : "");
      return "";
    }
    function drawFeed(d) {
      document.getElementById("dp-feed").innerHTML = table([
        { h: "Time", v: function (j) { return ft(j.finished_at || j.started_at || j.created_at); } },
        { h: "Step", v: function (j) { return esc(KIND[j.kind] || j.kind); } },
        { h: "Status", v: function (j) { return sp(j.status === "dead" ? "failed" : j.status); } },
        { h: "Took", num: true, v: function (j) { return j.finished_at && j.started_at ? Math.max(1, Math.round((Date.parse(j.finished_at) - Date.parse(j.started_at)) / 1000)) + " s" : (j.status === "running" ? "…" : "—"); } },
        { h: "What happened", v: function (j) { return '<span class="small">' + esc(eventText(j)) + "</span>"; } }], d.recent);
    }

    var MODE = "incremental", planned = null, FILTER = "";
    var TRIG = { manual: "By hand", schedule: "Schedule", api: "API" };
    var REGNAME = {}; regs.forEach(function (r) { REGNAME[r.code] = r.name; });
    function sat(c) { return c === "sentinel-1-rtc" ? "Sentinel-1" : "Sentinel-2"; }
    function pullStatus(p) { return sp(p.status === "partial" ? "partial" : p.status); }
    var ACTIVE = ["queued", "searching", "processing"];
    var NOW = { queued: "Waiting for the worker to start", searching: "Searching the archive", processing: "Processing images" };
    // what is running right now, above the plan, so nobody starts the same work twice
    function drawNow(d) {
      var on = d.pulls.filter(function (p) { return ACTIVE.indexOf(p.status) >= 0; });
      var other = d.recent.filter(function (j) { return j.status === "running" && !j.pull_id; });
      var lines = on.map(function (p) {
        return "<li><b>Pull #" + p.id + " · " + esc(NOW[p.status]) + "</b> · " + esc(sat(p.collection) + " · " + (p.region ? REGNAME[p.region] || p.region : "All regions")) + " · " + fd(p.start) + " to " + fd(p.end) +
          " · search " + p.chunks_done + "/" + p.chunks_total + " parts · images " + fn(p.process_done) + "/" + fn(p.process_total) + " processed</li>"; })
        .concat(other.map(function (j) { return "<li><b>" + esc(KIND[j.kind] || j.kind) + " is running</b> · " + esc(eventText(j)) + "</li>"; }));
      document.getElementById("dp-now").innerHTML = lines.length ?
        '<div class="note warn" style="border-left:4px solid var(--warn);margin-bottom:12px"><b>Running now</b><ul style="margin:6px 0 0;padding-left:20px">' + lines.join("") + "</ul></div>" :
        '<div class="note" style="margin-bottom:12px">Nothing is running now.</div>';
    }
    function drawFresh(f) {
      document.getElementById("dp-fresh").innerHTML = table([
        { h: "Region", v: function (x) { return esc(x.region_name); } },
        { h: "Satellite", v: function (x) { return esc(sat(x.collection)); } },
        { h: "Farms", num: true, v: function (x) { return fn(x.farms); } },
        { h: "Searched up to", v: function (x) { return x.covered_through ? fd(x.covered_through) : "Never"; } },
        { h: "Behind by", num: true, v: function (x) { return x.lag_days == null ? "—" : x.lag_days + " d"; } },
        { h: "Newest image", v: function (x) { return fd(x.latest_image_at); } },
        { h: "State", v: function (x) { return sp({ fresh: "fresh", aging: "aging", stale: "stale", never: "never", no_farms: "no_farms" }[x.state]); } },
        { h: "", v: function (x) { return x.state !== "fresh" ? '<button class="btn sm" data-catch="' + esc(x.region) + '" data-col="' + esc(x.collection) + '">Catch up</button>' : ""; } }], f.items);
      document.querySelectorAll("[data-catch]").forEach(function (b) { b.onclick = function () {
        setMode("incremental"); document.getElementById("dp-reg").value = b.dataset.catch; document.getElementById("dp-col").value = b.dataset.col;
        document.getElementById("dp-reason").value = "Catch up: data behind target"; document.getElementById("dp-reason").focus(); preview(); }; });
    }
    function drawPulls(list) {
      var rows = list.filter(function (p) {
        if (!FILTER) return true;
        if (FILTER === "active") return ["queued", "searching", "processing"].indexOf(p.status) >= 0;
        if (FILTER === "partial") return p.status === "partial" || p.status === "failed";
        return p.trigger === FILTER; });
      document.getElementById("dp-pulls").innerHTML = table([
        { h: "#", num: true, v: function (p) { return p.id; } },
        { h: "Started", v: function (p) { return ft(p.created_at) + '<div class="small muted">' + esc(TRIG[p.trigger] || p.trigger) + " · " + esc(p.requested_by) + "</div>"; } },
        { h: "What", v: function (p) { return esc(sat(p.collection) + " · " + (p.region ? REGNAME[p.region] || p.region : "All regions")) + '<div class="small muted">' + fd(p.start) + " to " + fd(p.end) + (p.mode === "incremental" ? " · catch-up" : "") + "</div>"; } },
        { h: "Why", v: function (p) { return '<span class="small">' + esc(p.reason || "—") + "</span>"; } },
        { h: "Status", v: pullStatus },
        { h: "Search", v: function (p) { return bar(p.chunks_done, p.chunks_total) + '<div class="small muted">' + p.chunks_done + "/" + p.chunks_total + " parts" + (p.chunks_failed ? ' · <span class="crit">' + p.chunks_failed + " failed</span>" : "") + "</div>"; } },
        { h: "Images", v: function (p) { return fn(p.found) + " found · " + fn(p.new) + " new" + '<div class="small muted">' + (p.options.auto_process === false ? "manual processing" : fn(p.process_done) + "/" + fn(p.process_total) + " processed" + (p.process_failed ? ' · <span class="crit">' + p.process_failed + " failed</span>" : "")) + "</div>"; } },
        { h: "", v: function (p) { return '<button class="btn sm" data-open="' + p.id + '">Open</button>' +
            (["queued", "searching", "processing"].indexOf(p.status) >= 0 ? ' <button class="btn sm" data-cancel="' + p.id + '">Cancel</button>' : "") +
            (p.status === "partial" || p.status === "failed" ? ' <button class="btn sm" data-retry="' + p.id + '">Retry failed</button>' : ""); } }], rows);
      document.querySelectorAll("#dp-pulls [data-cancel]").forEach(function (b) { b.closest("tr").style.background = "var(--warn-soft)"; });  // only active pulls can be cancelled
      document.querySelectorAll("[data-open]").forEach(function (b) { b.onclick = function () { openPull(b.dataset.open); }; });
      document.querySelectorAll("[data-cancel]").forEach(function (b) { b.onclick = function () { confirmAct("Cancel pull #" + b.dataset.cancel + "?", "Waiting parts are cancelled. Parts already running finish, and images they find are kept.", "Cancel pull", "/pulls/" + b.dataset.cancel + "/cancel"); }; });
      document.querySelectorAll("[data-retry]").forEach(function (b) { b.onclick = async function () { try { var r = await api("POST", "/pulls/" + b.dataset.retry + "/retry"); M.toast(r.jobs_requeued + " failed parts queued again"); load(); } catch (x) { M.toast(x.message); } }; });
    }
    function confirmAct(title, text, label, path) {
      M.modal("<h2>" + esc(title) + '</h2><p class="small">' + esc(text) + '</p><div class="row" style="justify-content:flex-end;gap:8px"><button class="btn" data-close>Keep it</button><button class="btn danger" id="ca-go">' + esc(label) + "</button></div>",
        function (m, close) { m.querySelector("#ca-go").onclick = async function () { try { await api("POST", path); M.toast("Done"); close(); load(); } catch (x) { M.toast(x.message); } }; });
    }
    async function openPull(id) {
      var p = await api("GET", "/pulls/" + id), d = p.detail;
      M.modal("<h2>Pull #" + p.id + " · " + esc(sat(p.collection)) + "</h2>" +
        '<p class="small muted" style="margin:0 0 8px">' + fd(p.start) + " to " + fd(p.end) + " · " + esc(p.region ? REGNAME[p.region] || p.region : "All regions") + " · " + esc(TRIG[p.trigger] || p.trigger) + " by " + esc(p.requested_by) + " · " + ft(p.created_at) + "</p>" +
        '<p class="small" style="margin:0 0 8px"><b>Why:</b> ' + esc(p.reason || "—") + " &nbsp; <b>Status:</b> " + pullStatus(p) + " &nbsp; <b>Archives used:</b> " + esc((p.providers || []).join(", ") || "—") + "</p>" +
        "<h3 style=\"font-size:13px;margin:12px 0 6px\">Search parts</h3>" + table([
          { h: "Region", v: function (c) { return esc(REGNAME[c.region] || c.region); } },
          { h: "Window", v: function (c) { return fd(c.start) + " – " + fd(c.end); } },
          { h: "Status", v: function (c) { return sp(c.status === "dead" ? "failed" : c.status); } },
          { h: "Tries", num: true, v: function (c) { return c.attempts; } },
          { h: "Found", num: true, v: function (c) { return c.found == null ? "—" : fn(c.found); } },
          { h: "New", num: true, v: function (c) { return c.new == null ? "—" : fn(c.new); } },
          { h: "Note", v: function (c) { return '<span class="small">' + esc(c.error || c.provider || "") + "</span>"; } }], d.chunks) +
        "<h3 style=\"font-size:13px;margin:12px 0 6px\">Images this pull brought in (" + d.scenes.length + ")</h3>" + table([
          { h: "Taken", v: function (s) { return fd(s.acquired_at); } },
          { h: "Tile", v: function (s) { return esc(s.tile_id || "—"); } },
          { h: "Cloud", num: true, v: function (s) { return s.cloud_pct == null ? "—" : Math.round(s.cloud_pct) + "%"; } },
          { h: "Status", v: function (s) { return sp(s.status); } },
          { h: "Farms", num: true, v: function (s) { return fn(s.farms_processed); } },
          { h: "Note", v: function (s) { return '<span class="small">' + esc(s.status_reason || "") + "</span>"; } },
          { h: "Raw data", v: function (s) { return '<button class="btn sm" data-raw="' + s.id + '">Files</button>'; } }], d.scenes) +
        '<div id="pm-raw" style="margin-top:8px"></div>' +
        '<div class="row" style="justify-content:flex-end;margin-top:12px;gap:8px"><button class="btn" id="pm-csv">Download farm values (CSV)</button><button class="btn" data-close>Close</button></div>',
        function (m) {
          m.querySelectorAll("[data-raw]").forEach(function (b) { b.onclick = async function () {
            var x = await api("GET", "/scenes/" + b.dataset.raw + "/raw");
            m.querySelector("#pm-raw").innerHTML = '<div class="note small"><b>' + esc(x.item_id) + "</b> (GeoTIFF, one file per band; links expire)<br>" +
              Object.keys(x.bands).map(function (k) { return '<a href="' + esc(x.bands[k]) + '" target="_blank" rel="noopener noreferrer">' + esc(k) + "</a>"; }).join(" · ") + "</div>";
          }; });
          m.querySelector("#pm-csv").onclick = async function () {
            var rows = await api("GET", "/pulls/" + p.id + "/values");
            if (!rows.length) { M.toast("No farm values from this pull"); return; }
            M.csv("pull-" + p.id + "-farm-values.csv", rows);
          };
        });
    }
    function setMode(m) {
      MODE = m; planned = null; document.getElementById("dp-pull").disabled = true; document.getElementById("dp-plan").innerHTML = "";
      document.querySelectorAll("#dp-mode .chip").forEach(function (c) { c.classList.toggle("on", c.dataset.m === m); });
      document.querySelectorAll(".dp-range").forEach(function (e) { e.hidden = m !== "range"; });
    }
    function body() {
      var c = document.getElementById("dp-cloud").value;
      return { mode: MODE, collection: document.getElementById("dp-col").value, region: document.getElementById("dp-reg").value || null,
        start: MODE === "range" ? document.getElementById("dp-s").value : null, end: MODE === "range" ? document.getElementById("dp-e").value : null,
        max_cloud: c === "" ? null : Number(c), auto_process: document.getElementById("dp-auto").checked,
        evaluate_after: document.getElementById("dp-evalafter").checked, reason: document.getElementById("dp-reason").value };
    }
    async function preview() {
      var b = body();
      if (MODE === "range" && (!b.start || !b.end || b.start > b.end)) { msg("Choose a start date that is not after the end date.", true); return; }
      try {
        var p = await api("POST", "/pulls/preview", b); planned = p;
        document.getElementById("dp-plan").innerHTML = '<div class="card" style="background:var(--surface-2,var(--bg));margin:0">' +
          '<div class="grid g4">' + kpi("Window", fd(p.start) + " – " + fd(p.end), "", p.days + " days") + kpi("Search parts", fn(p.chunks), "", "15-day parts × regions") +
          kpi("Images already held", fn(p.images_held), "", "kept, not fetched again") + kpi("Rules after", p.rules_will_run ? "Yes" : "No", "", p.rules_will_run ? "recent window" : "history: store only") + "</div>" +
          table([{ h: "Region", v: function (r) { return esc(r.name); } }, { h: "Farms", num: true, v: function (r) { return fn(r.farms); } },
            { h: "Cloud limit", num: true, v: function (r) { return r.max_cloud_pct + "%"; } }, { h: "Searched up to", v: function (r) { return r.covered_through ? fd(r.covered_through) : "Never"; } },
            { h: "Held in window", num: true, v: function (r) { return fn(r.images_held); } }], p.regions) +
          (p.warnings.length ? '<ul class="note warn small" style="margin:8px 0 0;padding-left:28px">' + p.warnings.map(function (w) { return "<li>" + esc(w) + "</li>"; }).join("") + "</ul>" : "") + "</div>";
        document.getElementById("dp-pull").disabled = !p.chunks || !!p.blocked_by;
        msg(p.blocked_by ? "Blocked: pull #" + p.blocked_by + " covers part of this window and is still running." : p.chunks ? "Plan ready. Add a reason, then start." : "Nothing to search.", !!p.blocked_by || !p.chunks);
      } catch (x) { planned = null; document.getElementById("dp-pull").disabled = true; msg(x.message, true); }
    }

    async function load() {
      var d = await api("GET", "/pipeline/data-status", undefined, { quiet: true });
      if (!alive || !document.getElementById("dp-kpis")) return;
      drawNow(d); drawFlow(d); drawFeed(d);
      var q = d.process_queue, busy = Object.keys(d.stages).some(function (k) { return d.stages[k].queued + d.stages[k].running > 0; });
      document.getElementById("dp-kpis").innerHTML = '<div class="grid g4">' +
        kpi("Fetched, not yet processed", fn(d.pending_scenes), "images", "Use Process pending images") +
        kpi("Processing now", fn(q.running), "running", fn(q.queued) + " waiting in the queue") +
        kpi("Failed", fn(q.failed), "images", q.failed ? "See Jobs & schedules to retry" : "None") +
        kpi("Worker", busy ? "Working" : "Idle", "", busy ? "This page refreshes by itself" : "Nothing in the queue") + "</div>";
      document.getElementById("dp-col-t").innerHTML = table([
        { h: "Satellite", v: function (c) { return esc(COL[c.collection] || c.collection); } },
        { h: "Images fetched", num: true, v: function (c) { return fn(c.scenes); } },
        { h: "Processed", v: function (c) { var p = c.by_status.processed || 0; return fn(p) + " " + bar(p, c.scenes); } },
        { h: "Waiting", num: true, v: function (c) { return fn(c.by_status.discovered || 0); } },
        { h: "Skipped / failed", num: true, v: function (c) { return fn((c.by_status.skipped || 0) + (c.by_status.failed || 0)); } },
        { h: "First image", v: function (c) { return fd(c.first_image); } }, { h: "Latest image", v: function (c) { return fd(c.latest_image); } },
        { h: "Last fetched", v: function (c) { return ft(c.last_fetched_at); } }], d.by_collection);
      document.getElementById("dp-month").innerHTML = table([
        { h: "Month", v: function (m) { return m.month; } }, { h: "Satellite", v: function (m) { return esc(m.collection === "sentinel-1-rtc" ? "Sentinel-1" : "Sentinel-2"); } },
        { h: "Fetched", num: true, v: function (m) { return fn(m.scenes); } }, { h: "Processed", num: true, v: function (m) { return fn(m.processed); } },
        { h: "Skipped", num: true, v: function (m) { return fn(m.skipped); } },
        { h: "Waiting", num: true, v: function (m) { return m.pending ? pill(fn(m.pending), "warn") : "0"; } }], d.by_month);
      drawPulls(d.pulls);
      drawFresh(await api("GET", "/pulls/freshness", undefined, { quiet: true }));
      clearTimeout(timer);
      if (alive) timer = setTimeout(load, busy ? 3000 : 15000);  // live: every 3 s while work is flowing
    }
    function on(id, f) { var e = document.getElementById(id); if (e) e.onclick = f; }
    on("dp-refresh", load);
    document.querySelectorAll("[data-days]").forEach(function (b) { b.onclick = function () {
      document.getElementById("dp-s").value = iso(new Date(Date.now() - Number(b.dataset.days) * 864e5)); document.getElementById("dp-e").value = iso(new Date()); planned = null; document.getElementById("dp-pull").disabled = true; }; });
    document.querySelectorAll("#dp-mode .chip").forEach(function (c) { c.onclick = function () { setMode(c.dataset.m); }; });
    ["dp-col", "dp-reg", "dp-s", "dp-e", "dp-cloud"].forEach(function (id) { document.getElementById(id).addEventListener("change", function () { planned = null; document.getElementById("dp-pull").disabled = true; }); });
    document.getElementById("dp-filter").onchange = function (e) { FILTER = e.target.value; load(); };
    on("dp-preview", preview);
    on("dp-pull", async function () {
      var b = body();
      if (!planned) { msg("Check the plan first.", true); return; }
      if (b.reason.trim().length < 5) { msg("Add a reason (at least 5 characters). It is kept in the audit trail.", true); document.getElementById("dp-reason").focus(); return; }
      try {
        var p = await api("POST", "/pulls", b);
        msg("Pull #" + p.id + " started: " + p.chunks_total + " parts. Progress shows under Pulls."); M.toast("Pull #" + p.id + " started");
        setMode(MODE); document.getElementById("dp-reason").value = ""; load();
      } catch (x) { msg(x.message, true); }
    });
    on("dp-proc", async function () { try { var r = await api("POST", "/pipeline/process-pending"); M.toast(r.queued + " images queued for processing"); load(); } catch (x) { msg(x.message, true); } });
    on("dp-eval", async function () { try { await api("POST", "/pipeline/evaluate", { programme: state.programme }); M.toast("Rule run queued"); load(); } catch (x) { msg(x.message, true); } });
    on("dp-base", async function () { try { await api("POST", "/pipeline/baselines"); M.toast("Baseline rebuild queued"); load(); } catch (x) { msg(x.message, true); } });
    on("dp-wx", async function () { try { await api("POST", "/pipeline/weather"); M.toast("Weather fetch queued"); load(); } catch (x) { msg(x.message, true); } });
    var stop = new MutationObserver(function () { if (!document.getElementById("dp-kpis")) { alive = false; clearTimeout(timer); stop.disconnect(); } });
    stop.observe(document.body, { childList: true, subtree: true });
    await load();
  });


  // ---------------------------------------------------------------- Imagery pipeline (FR-SAT-01..04)

  C.register("pipeline", async function (v) {
    var p = await api("GET", "/pipeline/overview"), sensor = "all", selected = null;
    var k = p.kpis, q = p.plot_quality_last_pass;
    v.innerHTML = head("Monitor · imagery pipeline · data operations", "Is fresh imagery arriving on time?",
      "Every Sentinel-2 pass over the monitored farms is read, cleaned and turned into farm and 10 m cell values. Cloudy monsoon passes are backed up by Sentinel-1 radar.",
      ["FR-SAT-01", "FR-SAT-02", "FR-SAT-03", "FR-SAT-04"], M.can("pipeline:run") ? '<a class="btn" href="#/pipeline?jobs=1" id="pl-jobs">Jobs & schedules</a>' : "") +
      '<div class="grid g4">' + kpi("Sentinel-2 passes", k.passes, "", k.usable_passes + " usable (≤ 40% cloud) · " + k.scenes_s2 + " tiles") + kpi("Radar passes", k.scenes_s1, "", "Sentinel-1 RTC through cloud") +
      kpi("Last usable image", fd(k.last_usable_image), "", k.days_since_last_image + " days ago") + kpi("Farm observations", fn(k.farm_observations), "", fn(k.cell_grids) + " 10 m cell grids") + "</div>" +
      '<div class="card"><div class="card-head"><div><h2>Cloud cover on each pass this season</h2><p>Bars at or below 40% are usable; 40–70% partial (lower weight); above 70% cloudy (skipped). ◆ marks a radar pass.</p></div></div><div style="height:240px"><canvas id="pl-cloud"></canvas></div></div>' +
      '<div class="grid g2"><div class="card"><div class="card-head"><div><h2>Processing steps · <span class="mono" id="pl-sc"></span></h2><p>What happened to the selected image before it reached farmers (real timings)</p></div></div><div class="chain" id="pl-chain"></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>Plot-level quality, latest pass</h2><p>Share of clear pixels inside each farm on ' + fd(q.date) + "</p></div></div>" +
      [["usable", "Usable (≥ 70% clear)", "--good"], ["partial", "Partial (30–70%, lower weight)", "--warn"], ["cloudy", "Cloudy (< 30%, skipped; radar estimate if within 3 days)", "--muted"]].map(function (x) {
        var tot = (q.usable || 0) + (q.partial || 0) + (q.cloudy || 0) || 1;
        return '<div style="margin-bottom:8px"><div class="row" style="justify-content:space-between"><span>' + x[1] + "</span><b>" + (q[x[0]] || 0) + '</b></div><div class="bar"><i style="width:' + (100 * (q[x[0]] || 0) / tot) + "%;background:var(" + x[2] + ')"></i></div></div>';
      }).join("") + "</div></div>" +
      '<div class="grid g2"><div class="card"><div class="card-head"><div><h2>Scene catalogue</h2><p>Every optical and radar pass. Click a row for its processing steps.</p></div><div class="seg" id="pl-sens"><button class="on" data-v="all">All</button><button data-v="sentinel-2-l2a">Sentinel-2</button><button data-v="sentinel-1-rtc">Sentinel-1</button></div></div><div id="pl-t"></div></div>' +
      '<div class="grid" style="align-content:start"><div class="card"><div class="card-head"><div><h2>AOI masks</h2><p>Ingestion scope built from monitored farms, by admin level</p></div></div>' +
      table([{ h: "Level", v: function (r) { return esc(r.level); } }, { h: "Units", num: true, v: function (r) { return r.units; } }, { h: "Farms", num: true, v: function (r) { return r.farms; } }, { h: "Acres", num: true, v: function (r) { return fn(r.acres, 1); } }], p.aoi_masks) + "</div>" +
      '<div class="card"><div class="card-head"><div><h2>Archive</h2></div></div><dl class="kv"><dt>Scenes catalogued</dt><dd>' + fn(p.archive.scenes_catalogued) + "</dd><dt>History from</dt><dd>" + fd(p.archive.history_from) + "</dd><dt>Raw scenes</dt><dd>" + esc(p.archive.raw_storage) + "</dd><dt>Derived values</dt><dd>" + esc(p.archive.derived) + "</dd></dl></div></div></div>" +
      '<div id="pl-ops"></div>';
    var mu = col("--muted"), ln = col("--line");
    var radarSet = {}; p.radar_dates.forEach(function (d) { radarSet[d] = 1; });
    C.addChart(new Chart(document.getElementById("pl-cloud"), { data: { labels: p.cloud_by_pass.map(function (x) { return x.date.slice(5); }),
      datasets: [{ type: "bar", label: "Cloud %", data: p.cloud_by_pass.map(function (x) { return x.cloud_pct; }), backgroundColor: p.cloud_by_pass.map(function (x) { return x.flag === "usable" ? col("--brand") : x.flag === "partial" ? col("--warn") : "#C9C3D3"; }) },
        { type: "line", label: "Usable limit 40%", data: p.cloud_by_pass.map(function () { return 40; }), borderColor: col("--ink-2"), borderDash: [5, 5], pointRadius: 0 },
        { type: "line", label: "◆ Radar pass (Sentinel-1)", data: p.cloud_by_pass.map(function (x) {
          var d = new Date(x.date); return p.radar_dates.some(function (r) { return Math.abs(new Date(r) - d) <= 3 * 864e5; }) ? 97 : null; }),
          showLine: false, pointStyle: "rectRot", pointRadius: 7, borderColor: col("--info"), backgroundColor: col("--info") }] },
      options: { maintainAspectRatio: false, plugins: { legend: { labels: { color: mu } } }, scales: { x: { ticks: { color: mu }, grid: { display: false } }, y: { min: 0, max: 100, ticks: { color: mu }, grid: { color: ln } } } } }));
    function chain(s) {
      document.getElementById("pl-sc").textContent = s ? (s.platform || s.collection) + " " + ft(s.acquired_at) : "";
      document.getElementById("pl-chain").innerHTML = s && s.steps ? s.steps.map(function (st) { return '<div class="step"><i>✓</i><div><b>' + esc(st.name) + '</b><br><span class="small muted">' + esc(st.detail) + "</span></div><span class=\"small mono\">" + (st.seconds == null ? "" : st.seconds + " s") + "</span></div>"; }).join("") +
        '<div class="step"><i>✓</i><div><b>Check rules and send advice</b><br><span class="small muted">' + (s.hours_to_action == null ? "rule run after processing" : s.hours_to_action + " h from image found to advice") + "</span></div><span></span></div>" : '<div class="empty">Steps are recorded for images processed from now on.</div>';
    }
    function tableDraw() {
      var rows = p.scenes.filter(function (s) { return sensor === "all" || s.collection === sensor; }).slice(0, 80);
      document.getElementById("pl-t").innerHTML = table([{ h: "Acquired", v: function (s) { return ft(s.acquired_at); } }, { h: "Satellite", v: function (s) { return esc(s.platform || s.collection); } },
        { h: "Tile / track", v: function (s) { return '<span class="mono">' + esc(s.tile_id || "") + "</span>"; } }, { h: "Cloud", num: true, v: function (s) { return s.cloud_pct == null ? "—" : Math.round(s.cloud_pct) + "%"; } },
        { h: "Result", v: function (s) { return sp(s.status === "processed" ? s.flag : s.status); } }, { h: "Farms updated", num: true, v: function (s) { return s.farms_updated; } },
        { h: "Hours to action", num: true, v: function (s) { return s.hours_to_action == null ? "—" : s.hours_to_action; } }], rows, function (s) { return 'data-sc="' + s.id + '"'; });
      v.querySelectorAll("tr[data-sc]").forEach(function (tr) { tr.onclick = function () { chain(p.scenes.filter(function (s) { return String(s.id) === tr.dataset.sc; })[0]); }; });
    }
    segBind(document.getElementById("pl-sens"), function (s) { sensor = s; tableDraw(); });
    tableDraw(); chain(p.scenes.filter(function (s) { return s.steps; })[0] || p.scenes[0]);
    if (M.can("pipeline:run")) { var ops = document.createElement("div"); document.getElementById("pl-ops").appendChild(ops); await C.viewOps(ops); }
  });

  // ---------------------------------------------------------------- Workflow board (X-13)

  C.register("workflow", async function (v) {
    var f = { item_type: "", priority: "", area: "", overdue: false }, selected = null;
    v.innerHTML = head("Act · from signal to verified action", "Workflow board",
      "Every satellite signal, boundary request and data fix moves through the same steps: review, approve, field work, verification, close.",
      ["FR-SAT-11", "FR-SAT-12", "FR-SAT-13", "FR-FLD-04", "FR-AI-01", "X-13"]) +
      help("What each column means", [["New", "Created by a satellite rule, a data check or a person. High-priority, low-confidence and stale items wait here for approval."],
        ["In review", "An agronomist checks the evidence. Approving needs the agronomist role (FR-AI-01)."], ["Approved", "Approved; Send to LRP dispatches the task card to the LRP covering the farm."],
        ["In field", "The LRP must visit. Overdue items escalate to the FPO manager, then 2 days later to the agronomy lead (FR-FLD-04)."],
        ["Verified", "Visit logged with geo-tagged evidence. Verified crop actions earn PoP compliance credit (FR-SAT-13)."], ["Closed", "Done or rejected with a reason; rejections feed rule calibration. Last 14 days shown."]]) +
      '<div id="wf-k" class="grid g4"></div><div class="card"><div class="filters"><div class="seg" id="wf-type"><button class="on" data-v="">All</button><button data-v="crop">Crop actions</button><button data-v="enrol">Boundary walks</button><button data-v="dq">Data fixes</button></div>' +
      '<label class="field"><span>Priority</span><select id="wf-p"><option value="">Any</option><option>high</option><option>medium</option><option>low</option></select></label>' +
      '<label class="field"><span>Area</span><input id="wf-a" placeholder="taluk or village"></label><label class="row small"><input type="checkbox" id="wf-o" style="width:auto;min-height:0"> Overdue only</label></div></div>' +
      '<div class="grid" style="grid-template-columns:minmax(0,1fr) 380px;align-items:start"><div class="board" id="wf-b"></div><div class="card" id="wf-d" style="position:sticky;top:70px"><div class="empty">Select a card to see its history and take the next step.</div></div></div>';
    async function load() {
      var b = await api("GET", "/board" + qs({ programme: state.programme, item_type: f.item_type, priority: f.priority, area: f.area, overdue: f.overdue || null }));
      var kk = b.kpis;
      document.getElementById("wf-k").innerHTML = kpi("Open items", kk.open) + kpi("Awaiting approval", kk.awaiting_approval, "", "FR-AI-01") + kpi("Overdue", kk.overdue, "", kk.escalated + " escalated") + kpi("Verified / closed (14 d)", kk.verified_14d);
      document.getElementById("wf-b").innerHTML = Object.keys(STAGE).map(function (s) {
        return '<div class="bcol"><h3><span>' + STAGE[s] + "</span><span>" + b.counts[s] + "</span></h3>" + b.columns[s].slice(0, 60).map(function (a) {
          return '<button class="bcard' + (selected === a.id ? " on" : "") + '" data-id="' + a.id + '"><span class="row" style="justify-content:space-between">' + pill(TYPE[a.item_type]) + pp(a.priority) + "</span><b>" + esc(a.title) + '</b><span class="small muted">' + esc(a.farm || a.area_name || "") + (a.assignee ? " · " + esc(a.assignee) : "") + "</span>" +
            '<span class="row small">' + (a.overdue ? pill("overdue", "crit") : a.due_at ? '<span class="muted">due ' + fd(a.due_at) + "</span>" : "") + (a.stale ? pill("scout first", "warn") : "") + (a.escalation_level ? pill("escalated L" + a.escalation_level, "crit") : "") + (a.pop_credit ? pill("PoP credit", "good") : "") + "</span></button>";
        }).join("") + (b.columns[s].length > 60 ? '<div class="small muted">+' + (b.columns[s].length - 60) + " more</div>" : "") + "</div>";
      }).join("");
      v.querySelectorAll(".bcard").forEach(function (c) { c.onclick = function () { selected = Number(c.dataset.id); v.querySelectorAll(".bcard").forEach(function (x) { x.classList.toggle("on", x === c); }); drawer(selected); }; });
      if (selected) drawer(selected);
    }
    async function drawer(id) {
      var d = document.getElementById("wf-d");
      d.innerHTML = await itemHtml(id, true);
      bindItem(d, id, load);
    }
    segBind(document.getElementById("wf-type"), function (t) { f.item_type = t; load(); });
    document.getElementById("wf-p").onchange = function (e) { f.priority = e.target.value; load(); };
    var tt; document.getElementById("wf-a").oninput = function (e) { clearTimeout(tt); tt = setTimeout(function () { f.area = e.target.value.trim(); load(); }, 300); };
    document.getElementById("wf-o").onchange = function (e) { f.overdue = e.target.checked; load(); };
    await load();
  });

  async function itemHtml(id, compact) {
    var a = await api("GET", "/alerts/" + id);
    var acts = a.allowed_actions || [];
    return (compact ? '<div class="row" style="justify-content:space-between"><span class="mono small">#' + a.id + " · " + esc(a.rule_code) + '</span><a class="small" href="#/alert/' + a.id + '">Open full view →</a></div>' : "") +
      "<h2 style='margin:6px 0'>" + esc(a.title) + '</h2><div class="row">' + pill(TYPE[a.item_type]) + sp(a.status) + pp(a.priority) + (a.confidence !== "high" ? pill(a.confidence + " confidence", "warn") : "") +
      (a.requires_approval ? pill("needs approval", "warn") : "") + (a.stale ? pill("scout first", "warn") : "") + (a.pop_credit ? pill("PoP credit", "good") : "") + "</div>" +
      '<dl class="kv" style="margin-top:10px"><dt>Farm / area</dt><dd>' + (a.farm_id ? '<a href="#/plot/' + a.farm_id + '">' + esc(a.farm) + "</a> · " + esc(C.adminText(a.admin)) : esc(a.area_name || "—")) + "</dd>" +
      "<dt>Due</dt><dd>" + fd(a.due_at) + (a.overdue ? " " + pill("overdue", "crit") : "") + "</dd><dt>Data age</dt><dd>" + (a.data_age_days == null ? "—" : a.data_age_days + " days") + "</dd>" +
      "<dt>Seen</dt><dd>" + a.occurrences + "× · first " + fd(a.first_fired_at) + "</dd>" + (a.escalation_level ? "<dt>Escalation</dt><dd>" + (a.escalation_level === 1 ? "FPO manager" : "Agronomy lead") + "</dd>" : "") + "</dl>" +
      (a.why && a.why.length ? '<h3 style="margin-top:10px">Why</h3><ul class="why">' + a.why.map(function (w) { return "<li>" + esc(w) + "</li>"; }).join("") + "</ul>" : "") +
      '<div class="note small" style="margin-top:8px"><span><b>Advice:</b> ' + esc(a.advice) + "</span></div>" +
      (acts.length ? '<div class="row" style="margin-top:10px">' + acts.map(function (x) { return '<button class="btn sm' + (x === "approve" || x === "dispatch" ? " primary" : x === "reject" ? " danger" : "") + '" data-act="' + x + '">' + ACTION[x] + "</button>"; }).join("") + "</div>" : "") +
      (M.can("validations:write") && ["approved", "in_field"].indexOf(a.status) >= 0 ? '<button class="btn primary sm" style="margin-top:8px" data-validate="1">Record field check</button>' : "") +
      '<h3 style="margin-top:14px">History</h3><div class="timeline">' + a.events.map(function (e) { return '<div class="ev"><b>' + esc(e.event.replace(/_/g, " ")) + "</b> · " + esc(e.actor) + ' <span class="small muted">' + ft(e.at) + "</span>" + (e.note ? '<div class="small">' + esc(e.note) + "</div>" : "") + "</div>"; }).join("") + "</div>" +
      (a.validations.length ? '<h3 style="margin-top:12px">Field checks</h3>' + a.validations.map(function (x) {
        return '<div style="margin:6px 0">' + pill(x.outcome.replace("_", " "), x.outcome === "not_found" ? "crit" : "good") + ' <span class="small">' + ft(x.observed_at) + (x.distance_m != null ? " · " + Math.round(x.distance_m) + " m from farm " + (x.geofence_ok ? "✓" : "(outside geo-fence)") : "") + " · " + esc(x.notes) + "</span>" +
          '<div class="row">' + x.photos.map(function (p) { p = esc(M.url(p)); return '<a href="' + p + '" target="_blank" rel="noopener"><img src="' + p + '" style="width:72px;height:72px;object-fit:cover;border-radius:6px"></a>'; }).join("") + "</div></div>";
      }).join("") : "") +
      (!compact ? '<details style="margin-top:12px"><summary class="small muted">Full evaluation trace (X-05)</summary><pre class="mono" style="white-space:pre-wrap;max-height:320px;overflow:auto">' + esc(JSON.stringify((a.evidence || {}).trace, null, 2)) + "</pre></details>" : "");
  }
  function bindItem(el, id, after) {
    el.querySelectorAll("[data-act]").forEach(function (b) { b.onclick = function () { actionModal(id, b.dataset.act, after); }; });
    var vb = el.querySelector("[data-validate]"); if (vb) vb.onclick = function () { validateModal(id, after); };
  }
  async function actionModal(id, action, after) {
    var officers = action === "dispatch" || action === "assign" ? await api("GET", "/field-officers") : [];
    var needNote = action === "reject";
    M.modal("<h2>" + ACTION[action] + "</h2>" + (officers.length ? '<label class="field"><span>Field officer</span><select id="m-o"><option value="">Automatic: least-loaded LRP covering the area</option>' + officers.map(function (o) { return '<option value="' + o.id + '">' + esc(o.name) + " — " + esc(((o.territory || {}).areas || []).join(", ")) + "</option>"; }).join("") + "</select></label>" : "") +
      '<label class="field"><span>Note' + (needNote ? " (required)" : action === "close" ? " (required unless verified in the field)" : "") + '</span><textarea id="m-n"></textarea></label>' +
      '<div class="row" style="justify-content:flex-end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="m-ok">Confirm</button></div>', function (el, close) {
      el.querySelector("#m-ok").onclick = async function () {
        var body = { note: el.querySelector("#m-n").value }, o = el.querySelector("#m-o"); if (o && o.value) body.assignee_id = Number(o.value);
        await api("POST", "/alerts/" + id + "/actions/" + action, body); close(); M.toast(ACTION[action] + ": done"); after();
      };
    });
  }
  function validateModal(id, after) {
    M.modal('<h2>Record field check</h2><div class="chips" id="v-o"><button class="chip on" data-v="confirmed">Problem confirmed</button><button class="chip" data-v="partial">Partly</button><button class="chip" data-v="not_found">Not found</button></div><label class="field"><span>Notes</span><textarea id="v-n"></textarea></label>' +
      '<div class="row" style="justify-content:flex-end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="v-ok">Save</button></div>', function (el, close) {
      var out = "confirmed";
      el.querySelectorAll("#v-o .chip").forEach(function (c) { c.onclick = function () { out = c.dataset.v; el.querySelectorAll("#v-o .chip").forEach(function (x) { x.classList.toggle("on", x === c); }); }; });
      el.querySelector("#v-ok").onclick = async function () { await api("POST", "/alerts/" + id + "/validations", { outcome: out, observed_at: new Date().toISOString(), notes: el.querySelector("#v-n").value }); close(); M.toast("Field check saved"); after(); };
    });
  }
  C.register("item", async function (v, id) {
    document.getElementById("crumb").textContent = "Workflow board › #" + id;
    v.innerHTML = '<div class="row"><a class="btn sm" href="#/workflow">← Workflow board</a></div><div class="card" id="it">' + await itemHtml(id, false) + "</div>";
    bindItem(v, id, function () { C.route(); });
  });

  // ---------------------------------------------------------------- Field & farmer app preview (FR-SAT-06/12/14)

  C.register("field-preview", async function (v) {
    var lang = "kn";
    var b = await api("GET", "/board" + qs({ programme: state.programme }));
    var items = b.columns.in_field.concat(b.columns.approved);
    var crop = items.filter(function (a) { return a.item_type === "crop" && a.farm_id; })[0] || items.filter(function (a) { return a.farm_id; })[0];
    var walk = items.filter(function (a) { return a.item_type === "enrol"; })[0];
    v.innerHTML = head("Act · field app (works offline) and WhatsApp", "What the LRP and the farmer see",
      "Workflow items reach the field as simple cards: where, how much area, what to do, by when, and why. Farmers see plain labels in Kannada, never raw numbers.",
      ["FR-SAT-06", "FR-SAT-12", "FR-SAT-14", "X-02", "X-11"], '<div class="seg" id="fp-l"><button class="on" data-v="kn">ಕನ್ನಡ</button><button data-v="en">English</button></div><a class="btn primary" href="/field" target="_blank" rel="noopener">Open the field app</a>') +
      '<div class="phones" id="fp"></div><p class="small muted" style="text-align:center">Kannada text is a draft for review by the programme\'s Kannada agronomy team. Cards below use live items from the workflow board.</p>';
    async function draw() {
      var html = [];
      if (crop) {
        var tc = await api("GET", "/alerts/" + crop.id + "/task-card?lang=en");
        html.push('<div class="phone"><div class="ph-top">LRP app · task card</div><div class="ph-body"><div id="fp-map" style="height:170px;border-radius:8px"></div><b>' + esc(tc.title) + '</b><div class="small">' + esc(tc.advice) + '</div><dl class="kv small"><dt>Where</dt><dd>' + esc(tc.where) + "</dd><dt>By when</dt><dd>" + fd(tc.by_when) + "</dd><dt>Why</dt><dd>" + esc((tc.why || [])[0] || "") + "</dd><dt>Data</dt><dd>" + (tc.data_age_days == null ? "—" : tc.data_age_days + " days old") + (tc.stale ? " · scout first" : "") + "</dd><dt>Geo-fence</dt><dd>Check-in within " + tc.geofence_m + ' m</dd></dl><button class="btn primary">Start visit</button></div></div>');
        var fv = await api("GET", "/farms/" + crop.farm_id + "/farmer-view?lang=" + lang);
        html.push('<div class="phone"><div class="ph-top">WhatsApp · farmer card</div><div class="ph-body ' + (lang === "kn" ? "kn" : "") + '"><b>' + esc(fv.greeting) + " " + esc(crop.farm || "") + "</b>" +
          (fv.task ? '<div class="note"><span><b>' + esc(fv.task.title) + "</b><br>" + esc(fv.task.advice) + "</span></div>" : "") + (fv.stale_text ? '<div class="note warn">' + esc(fv.stale_text) + "</div>" : "") +
          fv.labels.map(function (l) { return '<div class="row" style="justify-content:space-between"><span>' + esc(l.label) + "</span>" + pill(l.status_text, { Healthy: "good", Monitor: "warn", Act: "crit" }[l.status] || "") + "</div>"; }).join("") +
          '<div class="small muted">' + (lang === "kn" ? "ಉಪಗ್ರಹ ಚಿತ್ರ: " : "Satellite image: ") + fd(fv.image_date) + '</div><button class="btn">' + esc(fv.footer) + "</button></div></div>");
      } else html.push('<div class="phone"><div class="ph-top">LRP app</div><div class="ph-body"><div class="empty">No crop action in the field right now.</div></div></div>');
      html.push('<div class="phone"><div class="ph-top">LRP app · stale data</div><div class="ph-body"><b>Scout first</b><div class="small">When the last clear image is older than 12 days (cloud), the card says <b>scout first</b>: the LRP checks on the ground before any advice goes to the farmer. The farmer gets no instruction from stale data (FR-SAT-14).</div><div class="note warn small">' + esc(lang === "kn" ? "ಇತ್ತೀಚೆಗೆ ಸ್ಪಷ್ಟ ಉಪಗ್ರಹ ಚಿತ್ರ ಸಿಕ್ಕಿಲ್ಲ. ಸಲಹೆ ನೀಡುವ ಮೊದಲು ನಿಮ್ಮ LRP ಭೇಟಿ ನೀಡುತ್ತಾರೆ." : "No clear satellite image recently. Your LRP will visit before giving advice.") + "</div></div></div>");
      html.push('<div class="phone"><div class="ph-top">LRP app · boundary walk</div><div class="ph-body"><b>' + esc(walk ? walk.title : "Walk farm boundaries") + '</b><div class="small">' + esc(walk ? (walk.area_name || walk.farm) : "Request from Coverage & enrolment") + '</div><div class="small">Walk the orchard edge with GPS. At least 6 points; finish near the start (gaps up to 25 m close automatically). Fixes worse than ±25 m are ignored.</div><a class="btn primary" href="/field" target="_blank" rel="noopener">Walk the perimeter</a></div></div>');
      document.getElementById("fp").innerHTML = html.join("");
      if (crop && document.getElementById("fp-map")) {
        var tcard = await api("GET", "/alerts/" + crop.id + "/task-card?lang=en");
        var m = C.addMap(L.map("fp-map", { zoomControl: false, attributionControl: false }));
        L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", { maxZoom: 19 }).addTo(m);
        var g = L.featureGroup().addTo(m);
        if (tcard.geometry) L.geoJSON(tcard.geometry, { style: { color: "#fff", weight: 2, fill: false } }).addTo(g);
        if (tcard.zone_cells) L.geoJSON(tcard.zone_cells, { style: { color: "#0000", fillColor: ZONE_COLOR[(tcard.zone || {}).status] || "#E0A326", fillOpacity: .8 } }).addTo(g);
        if (g.getLayers().length) m.fitBounds(g.getBounds(), { padding: [10, 10], maxZoom: 18 });
      }
    }
    segBind(document.getElementById("fp-l"), function (l) { lang = l; draw(); });
    await draw();
  });

  // ---------------------------------------------------------------- Rule calibration (FR-SAT-17)

  C.register("calibration", async function (v) {
    var prog = state.programme || (state.programmes[0] || {}).code;
    var c = await api("GET", "/calibration/summary?programme=" + encodeURIComponent(prog));
    var k = c.kpis;
    v.innerHTML = head("Govern · rules and models", "Are the satellite rules still right?", "Each rule is checked against what LRPs found in the field. Rules are re-validated every year before the monsoon and approved by two people.",
      ["FR-SAT-17", "FR-AI-04", "X-10"], '<a class="btn" href="#/rules">Open rule engine</a>') +
      '<div class="grid g4">' + kpi("Active rule set", esc(k.rule_set || "—"), "", "Live since " + fd(k.activated_at) + ", two approvals") + kpi("Alerts checked in the field", fn(k.checked), "", k.high_priority_checked_share == null ? "" : Math.round(k.high_priority_checked_share * 100) + "% of high-priority items checked (target 20%)") +
      kpi("Overall precision", k.precision == null ? "—" : Math.round(k.precision * 100), k.precision == null ? "" : "%", "Confirmed ÷ checked") + kpi("Rules to review", k.rules_to_review, "", "Precision below 65%") + "</div>" +
      '<div class="grid g2"><div class="card"><div class="card-head"><div><h2>Rule accuracy against field checks</h2><p><b>Precision</b>: of alerts LRPs checked, the share that were real. <b>Recall</b>: of real problems found while scouting, the share the satellite flagged.</p></div></div>' +
      table([{ h: "Rule", v: function (r) { return '<span class="mono">' + esc(r.rule_code) + "</span>"; } }, { h: "What it detects", v: function (r) { return esc(r.name); } }, { h: "Checked", num: true, v: function (r) { return r.checked; } },
        { h: "Precision", num: true, v: function (r) { return r.precision == null ? "—" : Math.round(r.precision * 100) + "%"; } }, { h: "Recall", num: true, v: function (r) { return r.recall == null ? "—" : Math.round(r.recall * 100) + "%"; } },
        { h: "Proposed change", v: function (r) { return esc(r.proposed_change || "—"); } }, { h: "Status", v: function (r) { return pill(r.status, r.status === "Review" ? "crit" : r.status === "OK" ? "good" : ""); } }], c.rules) + "</div>" +
      '<div class="card"><div class="card-head"><div><h2>Precision by month</h2><p>Share of alerts confirmed in the field. Target 75%.</p></div><select id="ca-r" style="width:auto">' + c.rules.map(function (r) { return '<option value="' + esc(r.rule_code) + '"' + (r.rule_code === "R-KOL-02" ? " selected" : "") + ">" + esc(r.rule_code) + "</option>"; }).join("") + '</select></div><div style="height:220px"><canvas id="ca-ch"></canvas></div>' +
      '<div class="timeline" style="margin-top:16px">' + c.timeline.map(function (t) { return '<div class="ev"><b>' + esc(t.when) + "</b> · " + esc(t.what) + "</div>"; }).join("") + "</div></div></div>";
    var chart = null;
    function draw(code) {
      if (chart) chart.destroy();
      var rows = c.monthly.filter(function (r) { return r.rule_code === code; });
      chart = C.addChart(new Chart(document.getElementById("ca-ch"), { type: "bar", data: { labels: rows.map(function (r) { return r.month.slice(0, 7); }),
        datasets: [{ label: "Precision", data: rows.map(function (r) { return r.precision == null ? null : Math.round(r.precision * 100); }), backgroundColor: col("--brand") }, { type: "line", label: "Target 75%", data: rows.map(function () { return 75; }), borderColor: col("--crit"), borderDash: [5, 5], pointRadius: 0 }] },
        options: { maintainAspectRatio: false, scales: { y: { min: 0, max: 100 } }, plugins: { legend: { labels: { color: col("--muted") } } } } }));
      if (!rows.length) document.getElementById("ca-ch").parentElement.insertAdjacentHTML("beforeend", '<div class="small muted">No field checks recorded for ' + esc(code) + " yet.</div>");
    }
    document.getElementById("ca-r").onchange = function (e) { draw(e.target.value); };
    draw(document.getElementById("ca-r").value);
  });

  // ---------------------------------------------------------------- Requirements & traceability

  C.register("requirements", async function (v) {
    var reqs = await (await fetch("/assets/requirements.json")).json();
    var cnt = { implemented: 0, partial: 0, planned: 0 }; reqs.forEach(function (r) { cnt[r.status]++; });
    var link = { pipeline: "#/pipeline", plot: "#/plot", config: "#/config", "field-preview": "#/field-preview", exceptions: "#/exceptions", rules: "#/rules", workflow: "#/workflow", calibration: "#/calibration", command: "#/command", coverage: "#/coverage", field: "/field" };
    v.innerHTML = head("Satellite crop intelligence · FRS section 8", "Requirement detail and traceability",
      "The 17 FRS requirements and 15 proposed additions, each with its behaviour, acceptance criteria and where it is implemented in this build.", null,
      '<button class="btn" id="rq-o">Expand all</button><button class="btn" id="rq-c">Collapse all</button>') +
      '<div class="grid g3">' + kpi("Implemented", cnt.implemented, "of " + reqs.length) + kpi("Partly implemented", cnt.partial, "", "Core in place; phase-2 item named") + kpi("Planned", cnt.planned) + "</div>" +
      '<div class="stack reqs">' + reqs.map(function (r) {
        var st = { implemented: "good", partial: "warn", planned: "" }[r.status];
        return '<details><summary><span class="mono"><b>' + esc(r.id) + "</b></span><span><b>" + esc(r.title) + '</b><br><span class="small muted">' + esc(r.intent) + "</span></span><span class=\"row\">" + pill(r.priority === "M" ? "Must" : r.priority === "S" ? "Should" : "Proposed") + pill(r.status, st) + "</span></summary>" +
          '<div class="grid g2" style="margin-top:8px"><div><h3>Behaviour and rules</h3><ul>' + r.behaviour.map(function (b) { return "<li>" + esc(b) + "</li>"; }).join("") + "</ul><h3>Acceptance</h3><ul>" + r.acceptance.map(function (b) { return "<li>" + esc(b) + "</li>"; }).join("") + "</ul></div>" +
          "<div><h3>In this build</h3><p>" + esc(r.implementation) + "</p>" + (r.api ? '<p class="small mono">' + esc(r.api) + "</p>" : "") + (r.route ? '<a class="btn sm" href="' + link[r.route] + '"' + (r.route === "field" ? ' target="_blank"' : "") + ">Open " + esc(r.v2_screen) + "</a>" : "") + "</div></div></details>";
      }).join("") + "</div>";
    document.getElementById("rq-o").onclick = function () { v.querySelectorAll(".reqs details").forEach(function (d) { d.open = true; }); };
    document.getElementById("rq-c").onclick = function () { v.querySelectorAll(".reqs details").forEach(function (d) { d.open = false; }); };
  });
})();
