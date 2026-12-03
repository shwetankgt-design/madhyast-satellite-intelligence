/* Madhyast Field: LRP farmer registration with "walk the perimeter". Works offline as drafts; syncs when online.
   Field order follows the Madhyast farmer survey. */
(function () {
  "use strict";
  var api = M.api, esc = M.esc;
  var root = document.getElementById("root");
  var DRAFTS = "madhyast.field.drafts";
  var opts = null, rec = null, step = 0, map = null, walk = null;

  var STEPS = [
    { id: "farmer", name: "Farmer" }, { id: "location", name: "Location" }, { id: "land", name: "Land & crop" },
    { id: "practices", name: "Practices & schemes" }, { id: "sales", name: "Sales" }, { id: "walk", name: "Walk the perimeter" },
    { id: "review", name: "Review & submit" },
  ];

  function blank() {
    return { local_id: "d" + Date.now(), external_id: "", farmer: { name: "", gender: null, age: null, phone: "", society: "", consent: false },
      location: { region: opts.region, admin: [] },
      farm: { crop: "arecanut", area_acres: null, plants: null, intercrops: [], irrigation_sources: [], soil_tested: false, insured: false, kcc: false,
        credit: false, pm_kisan: false, challenges: [], sale_type: null, channel: null, yield_qtl: null, survey_status: "submitted" },
      gps: null, boundary: null, saved_at: null };
  }
  function drafts() { return M.store(DRAFTS) || []; }
  function saveDraft(silent) {
    rec.saved_at = new Date().toISOString();
    var all = drafts().filter(function (d) { return d.local_id !== rec.local_id; });
    all.unshift(rec); M.store(DRAFTS, all.slice(0, 50));
    if (!silent) M.toast("Draft saved on this device");
  }
  function dropDraft(id) { M.store(DRAFTS, drafts().filter(function (d) { return d.local_id !== id; })); }

  // ------------------------------------------------------------------ geometry (preview only; server re-checks)
  function localXY(points) {
    var lat0 = points[0].lat * Math.PI / 180;
    return points.map(function (p) { return [p.lon * Math.cos(lat0) * 111320, p.lat * 110540]; });
  }
  function dist(a, b) { return Math.hypot(a[0] - b[0], a[1] - b[1]); }
  function walkMetrics(points) {
    if (points.length < 2) return { perimeter: 0, area_ac: 0, gap: null };
    var xy = localXY(points), per = 0, area = 0;
    for (var i = 1; i < xy.length; i++) per += dist(xy[i - 1], xy[i]);
    var gap = dist(xy[0], xy[xy.length - 1]);
    for (var j = 0; j < xy.length; j++) { var a = xy[j], b = xy[(j + 1) % xy.length]; area += a[0] * b[1] - b[0] * a[1]; }
    return { perimeter: per, area_ac: Math.abs(area) / 2 / 4046.856, gap: gap };
  }

  // ------------------------------------------------------------------ shell
  function appbar() {
    var u = M.session.user;
    return '<div class="appbar"><div><b>Madhyast Field</b><div class="sub"><span class="net' + (navigator.onLine ? "" : " off") + '"></span>' +
      (navigator.onLine ? "Online" : "Offline: saving drafts") + " · " + esc(u.name || u.subject) + '</div></div><span class="grow"></span>' +
      '<button id="home">Home</button><button id="out">Sign out</button></div>';
  }
  function bindBar() {
    document.getElementById("home").onclick = function () { stopWalk(); location.hash = ""; home(); };
    document.getElementById("out").onclick = M.logout;
  }

  async function home() {
    var d = drafts();
    var tasks = { items: [] };
    try {
      var bd = await api("GET", "/board", undefined, { quiet: true });
      tasks = { items: bd.columns.in_field.concat(bd.columns.approved).filter(function (a) { return a.assignee_id === M.session.user.id; }) };
    } catch (e) { tasks = { items: [] }; }
    root.innerHTML = '<div class="app">' + appbar() + '<div class="screen"><h1>Good day</h1><p class="muted" style="margin:0">Register farmers, walk farm boundaries and check satellite alerts.</p>' +
      '<button class="tile" id="t-new"><span class="ic">＋</span><span><b>Register new farmer</b><span>Farmer details, farm, schemes, sales and boundary walk</span></span></button>' +
      '<button class="tile" id="t-find"><span class="ic">⌕</span><span><b>Find a farmer</b><span>Update details or re-walk an existing farm</span></span></button>' +
      '<div class="label" style="margin-top:6px">Drafts on this device (' + d.length + ")</div>" +
      (d.length ? d.map(function (x) {
        return '<button class="tile" data-draft="' + esc(x.local_id) + '"><span class="ic">✎</span><span><b>' + esc(x.farmer.name || "Unnamed farmer") + "</b><span>" +
          esc(x.external_id || "new") + " · " + (x.boundary ? x.boundary.points.length + " boundary points · " : "") + "saved " + M.fmtTime(x.saved_at) + "</span></span></button>";
      }).join("") : '<div class="muted small">No drafts.</div>') +
      (d.length && navigator.onLine ? '<button class="btn" id="t-sync">Submit all drafts that are complete</button>' : "") +
      '<div class="label" style="margin-top:6px">My field tasks (' + tasks.items.length + ")</div>" +
      (tasks.items.length ? tasks.items.map(function (a) {
        return '<button class="tile" data-task="' + a.id + '"><span class="ic">' + ({ crop: "!", enrol: "⌖", dq: "✎" }[a.item_type] || "!") + '</span><span><b>' + esc(a.title) + "</b><span>" +
          esc(a.farm || a.area_name || "") + " · due " + M.fmtDate(a.due_at) + (a.overdue ? " · OVERDUE" : "") + (a.stale ? " · scout first" : "") + "</span></span></button>";
      }).join("") : '<div class="muted small">No open tasks assigned to you.</div>') + "</div></div>";
    bindBar();
    document.getElementById("t-new").onclick = function () { rec = blank(); step = 0; render(); };
    document.getElementById("t-find").onclick = findFarmer;
    root.querySelectorAll("[data-task]").forEach(function (b) { b.onclick = function () { taskCard(Number(b.dataset.task)); }; });
    root.querySelectorAll("[data-draft]").forEach(function (b) { b.onclick = function () { rec = drafts().filter(function (x) { return x.local_id === b.dataset.draft; })[0]; step = 0; render(); }; });
    var sync = document.getElementById("t-sync");
    if (sync) sync.onclick = async function () {
      var ok = 0;
      for (var i = 0; i < d.length; i++) {
        if (!d[i].farmer.name) continue;
        try { await submitRecord(d[i], true); dropDraft(d[i].local_id); ok++; } catch (e) { /* stays as draft */ }
      }
      M.toast(ok + " drafts submitted"); home();
    };
  }

  // ------------------------------------------------------------------ task card + field check (FR-SAT-12, X-02)
  async function taskCard(id) {
    stopWalkMapOnly();
    var lang = M.store("madhyast.field.lang") || "en";
    var tc = await api("GET", "/alerts/" + id + "/task-card?lang=" + lang);
    root.innerHTML = '<div class="app">' + appbar() + '<div class="screen"><div class="stepname">' + esc({ crop: "Crop action", enrol: "Boundary walk", dq: "Data fix" }[tc.type]) + " · #" + tc.id + "</div><h1>" + esc(tc.title) + "</h1>" +
      '<div class="seg" id="tl"><button data-l="en" class="' + (lang === "en" ? "on" : "") + '">English</button><button data-l="kn" class="' + (lang === "kn" ? "on" : "") + '">ಕನ್ನಡ</button></div>' +
      (tc.scout_first ? '<div class="note warn"><span><b>Scout first.</b> The last clear image is ' + tc.data_age_days + ' days old. Check on the ground before giving any advice.</span></div>' : "") +
      '<div id="tmap" class="walkmap" style="height:260px"></div>' +
      '<div class="card"><dl class="kv"><dt>Farm / area</dt><dd>' + esc(tc.farm || tc.area_name || "—") + "</dd><dt>Where</dt><dd>" + esc(tc.where) + "</dd><dt>By when</dt><dd>" + M.fmtDate(tc.by_when) + "</dd>" +
      "<dt>What to do</dt><dd>" + esc(tc.advice) + "</dd><dt>Why</dt><dd>" + esc((tc.why || []).join("; ") || "—") + "</dd><dt>Data age</dt><dd>" + (tc.data_age_days == null ? "—" : tc.data_age_days + " days") + "</dd></dl></div>" +
      (tc.type === "enrol" ? '<button class="btn primary bigbtn" id="go-walk">Walk a farm boundary now</button>' : "") +
      '<button class="btn primary bigbtn" id="check">Record field check</button><div class="small muted">Check-in must be within ' + tc.geofence_m + " m of the farm (geo-fence).</div></div></div>";
    bindBar();
    root.querySelectorAll("#tl button").forEach(function (b) { b.onclick = function () { M.store("madhyast.field.lang", b.dataset.l); taskCard(id); }; });
    map = L.map("tmap");
    L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", { maxZoom: 20, attribution: "Imagery © Esri" }).addTo(map);
    var g = L.featureGroup().addTo(map);
    if (tc.geometry) L.geoJSON(tc.geometry, { style: { color: "#fff", weight: 2, fillOpacity: .05 }, pointToLayer: function (_, ll) { return L.circleMarker(ll, { radius: 7 }); } }).addTo(g);
    if (tc.zone_cells) L.geoJSON(tc.zone_cells, { style: { color: "#0000", fillColor: "#E0A326", fillOpacity: .8 } }).addTo(g);
    if (g.getLayers().length) map.fitBounds(g.getBounds(), { padding: [20, 20], maxZoom: 18 }); else map.setView([14, 75.3], 9);
    var gw = document.getElementById("go-walk"); if (gw) gw.onclick = function () { rec = blank(); step = 5; render(); };
    document.getElementById("check").onclick = function () { checkForm(tc); };
  }

  function checkForm(tc) {
    stopWalkMapOnly();
    var photos = [], pos = null, outcome = "confirmed";
    root.innerHTML = '<div class="app">' + appbar() + '<div class="screen"><div class="stepname">Field check · #' + tc.id + "</div><h1>What did you find?</h1>" +
      '<div class="chips" id="oc"><button class="chip on" data-v="confirmed">Problem confirmed</button><button class="chip" data-v="partial">Partly</button><button class="chip" data-v="not_found">Not found</button></div>' +
      '<label class="field"><span>Notes</span><textarea id="nt" placeholder="What you saw, how many trees, what the farmer did"></textarea></label>' +
      '<div class="card stack"><b>Location (geo-tag)</b><div class="small muted" id="gp">Not captured</div><button class="btn" id="gb">Capture my location</button></div>' +
      '<div class="card stack"><b>Photos</b><input type="file" accept="image/*" capture="environment" id="ph" multiple><div class="row" id="pv"></div></div>' +
      '</div><div class="footer"><button class="btn" id="bk">Back</button><button class="btn primary" id="sv">Save field check</button></div></div>';
    bindBar();
    root.querySelectorAll("#oc .chip").forEach(function (c) { c.onclick = function () { outcome = c.dataset.v; root.querySelectorAll("#oc .chip").forEach(function (x) { x.classList.toggle("on", x === c); }); }; });
    document.getElementById("bk").onclick = function () { taskCard(tc.id); };
    document.getElementById("gb").onclick = function () {
      if (!window.isSecureContext || !navigator.geolocation) { M.toast("GPS needs HTTPS or localhost", true); return; }
      document.getElementById("gp").textContent = "Getting a fix…";
      navigator.geolocation.getCurrentPosition(function (p) { pos = { lon: p.coords.longitude, lat: p.coords.latitude, acc: p.coords.accuracy };
        document.getElementById("gp").textContent = pos.lat.toFixed(5) + ", " + pos.lon.toFixed(5) + " · ±" + Math.round(pos.acc) + " m"; },
        function (e) { document.getElementById("gp").textContent = "GPS failed: " + e.message; }, { enableHighAccuracy: true, timeout: 20000 });
    };
    document.getElementById("ph").onchange = async function (e) {
      for (var i = 0; i < e.target.files.length; i++) {
        var url = await shrink(e.target.files[i]);
        var r = await api("POST", "/media", { data_url: url, lon: pos && pos.lon, lat: pos && pos.lat });
        photos.push(r.id);
        document.getElementById("pv").insertAdjacentHTML("beforeend", '<img src="' + M.url(r.url) + '" style="width:72px;height:72px;object-fit:cover;border-radius:6px">');
      }
    };
    document.getElementById("sv").onclick = async function () {
      await api("POST", "/alerts/" + tc.id + "/validations", { outcome: outcome, observed_at: new Date().toISOString(), notes: document.getElementById("nt").value,
        lon: pos && pos.lon, lat: pos && pos.lat, photos: photos });
      M.toast(outcome === "not_found" ? "Saved: closed as a false alarm" : "Saved: task verified"); home();
    };
  }

  function shrink(file) {  // resize to max 1600 px JPEG before upload (2G networks)
    return new Promise(function (resolve, reject) {
      var img = new Image(), rd = new FileReader();
      rd.onload = function () { img.src = rd.result; };
      img.onload = function () {
        var k = Math.min(1, 1600 / Math.max(img.width, img.height)), c = document.createElement("canvas");
        c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
        c.getContext("2d").drawImage(img, 0, 0, c.width, c.height); resolve(c.toDataURL("image/jpeg", .8));
      };
      img.onerror = reject; rd.readAsDataURL(file);
    });
  }

  function findFarmer() {
    M.modal('<h2>Find a farmer</h2><label class="field"><span>Farmer name or ID</span><input id="q" autofocus></label><div class="stack" id="res"></div><div class="row" style="justify-content:flex-end"><button class="btn" data-close>Close</button></div>',
      function (el, close) {
        var t;
        el.querySelector("#q").oninput = function (e) {
          clearTimeout(t);
          t = setTimeout(async function () {
            if (e.target.value.length < 2) return;
            var rows = await api("GET", "/farms-lookup?q=" + encodeURIComponent(e.target.value));
            el.querySelector("#res").innerHTML = rows.map(function (r) { return '<button class="user-btn" data-ext="' + esc(r.external_id) + '"><span><b>' + esc(r.farmer) + '</b><br><span class="mono small">' + esc(r.external_id) + "</span></span>" +
              '<span class="pill">' + esc(r.tier) + "</span></button>"; }).join("") || '<div class="muted small">No match.</div>';
            el.querySelectorAll("[data-ext]").forEach(function (b) { b.onclick = async function () { close(); await loadExisting(b.dataset.ext); }; });
          }, 250);
        };
      });
  }

  async function loadExisting(ext) {
    var r = await api("GET", "/field/registrations/" + encodeURIComponent(ext));
    rec = blank();
    rec.external_id = r.external_id; rec.farmer = Object.assign(rec.farmer, r.farmer); rec.location = r.location;
    rec.farm = Object.assign(rec.farm, r.farm); rec.existing = { farm_id: r.farm_id, boundary_status: r.boundary_status, issues: r.boundary_issues, tier: r.monitor_tier };
    step = 0; render();
  }

  // ------------------------------------------------------------------ wizard
  function render() {
    stopWalkMapOnly();
    var s = STEPS[step];
    root.innerHTML = '<div class="app">' + appbar() + '<div class="steps">' + STEPS.map(function (_, i) { return '<i class="' + (i <= step ? "on" : "") + '"></i>'; }).join("") + "</div>" +
      '<div class="screen"><div><div class="stepname">Step ' + (step + 1) + " of " + STEPS.length + "</div><h1>" + esc(s.name) + "</h1></div>" +
      (rec.existing && step === 0 ? '<div class="note">Editing existing farm <b class="mono">' + esc(rec.external_id) + "</b> (boundary: " + esc(rec.existing.boundary_status) + ", monitoring: " + esc(rec.existing.tier) + ")</div>" : "") +
      '<div id="body" class="stack" style="gap:14px"></div></div>' +
      '<div class="footer">' + (step > 0 ? '<button class="btn" id="back">Back</button>' : '<button class="btn" id="draft">Save draft</button>') +
      (step < STEPS.length - 1 ? '<button class="btn primary" id="next">Next</button>' : '<button class="btn primary" id="submit">Submit</button>') + "</div></div>";
    bindBar();
    var body = document.getElementById("body");
    ({ farmer: stepFarmer, location: stepLocation, land: stepLand, practices: stepPractices, sales: stepSales, walk: stepWalk, review: stepReview })[s.id](body);
    var back = document.getElementById("back"); if (back) back.onclick = function () { collect(); step--; saveDraft(true); render(); };
    var dr = document.getElementById("draft"); if (dr) dr.onclick = function () { collect(); saveDraft(); };
    var nx = document.getElementById("next"); if (nx) nx.onclick = function () { collect(); var err = validate(s.id); if (err) { M.toast(err, true); return; } step++; saveDraft(true); render(); };
    var sb = document.getElementById("submit"); if (sb) sb.onclick = function () { submitRecord(rec, false); };
    window.scrollTo(0, 0);
  }

  var collect = function () {};

  function input(id, label, value, attrs, hint) {
    return '<label class="field"><span>' + esc(label) + "</span><input id=\"" + id + '" value="' + esc(value == null ? "" : value) + '" ' + (attrs || "") + ">" + (hint ? "<small>" + esc(hint) + "</small>" : "") + "</label>";
  }
  function chips(id, options, selected, single) {
    return '<div class="chips" id="' + id + '" data-single="' + (single ? 1 : 0) + '">' + options.map(function (o) {
      var val = typeof o === "string" ? o : o[0], lab = typeof o === "string" ? o : o[1];
      var on = single ? selected === val : (selected || []).indexOf(val) >= 0;
      return '<button type="button" class="chip' + (on ? " on" : "") + '" data-v="' + esc(val) + '">' + esc(lab) + "</button>";
    }).join("") + "</div>";
  }
  function bindChips(el) {
    el.querySelectorAll(".chips").forEach(function (c) {
      c.querySelectorAll(".chip").forEach(function (b) {
        b.onclick = function () {
          if (c.dataset.single !== "1") { b.classList.toggle("on"); return; }
          var wasOn = b.classList.contains("on");  // single choice; tapping the chosen chip clears it
          c.querySelectorAll(".chip").forEach(function (x) { x.classList.remove("on"); });
          if (!wasOn) b.classList.add("on");
        };
      });
    });
  }
  function chipVals(id) { return Array.from(document.querySelectorAll("#" + id + " .chip.on")).map(function (b) { return b.dataset.v; }); }
  function toggle(id, label, on) { return '<label class="toggle"><span>' + esc(label) + '</span><input type="checkbox" id="' + id + '"' + (on ? " checked" : "") + "></label>"; }
  function val(id) { var e = document.getElementById(id); return e ? e.value.trim() : ""; }
  function num(id) { var v = val(id); return v === "" ? null : Number(v); }

  function stepFarmer(el) {
    var f = rec.farmer;
    el.innerHTML = input("ext", "Farmer / farm ID", rec.external_id, 'placeholder="Leave blank to generate"', "Use the ID from the survey register if the farmer already has one") +
      input("name", "Farmer name *", f.name, 'autocomplete="off"') +
      '<div class="field"><span>Gender</span>' + chips("gender", [["M", "Male"], ["F", "Female"], ["O", "Other"]], f.gender, true) + "</div>" +
      '<div class="grid g2" style="grid-template-columns:1fr 1fr">' + input("age", "Age", f.age, 'type="number" inputmode="numeric" min="14" max="110"') +
      input("phone", "Mobile number", f.phone, 'type="tel" inputmode="tel" placeholder="+91…"') + "</div>" +
      '<label class="field"><span>Society / FPO</span><input id="society" list="soc" value="' + esc(f.society || "") + '" placeholder="Not a member"><datalist id="soc">' +
      opts.societies.map(function (s) { return '<option value="' + esc(s) + '">'; }).join("") + "</datalist></label>" +
      toggle("consent", "Farmer agrees to receive advisories and share farm data with Madhyast", f.consent);
    bindChips(el);
    collect = function () {
      rec.external_id = val("ext"); f.name = val("name"); f.gender = chipVals("gender")[0] || null; f.age = num("age");
      f.phone = val("phone"); f.society = val("society"); f.consent = document.getElementById("consent").checked;
    };
  }

  function stepLocation(el) {
    var levels = (opts.regions.filter(function (r) { return r.code === rec.location.region; })[0] || {}).admin_levels || opts.admin_levels;
    var cur = {}; (rec.location.admin || []).forEach(function (a) { cur[a.level_name] = a.name; });
    el.innerHTML = '<label class="field"><span>Region</span><select id="region">' + opts.regions.map(function (r) { return '<option value="' + esc(r.code) + '">' + esc(r.name) + "</option>"; }).join("") + "</select></label>" +
      levels.map(function (lv, i) { return '<label class="field"><span>' + esc(lv[0].toUpperCase() + lv.slice(1)) + '</span><input id="lv' + i + '" list="dl' + i + '" value="' + esc(cur[lv] || "") + '"><datalist id="dl' + i + '"></datalist></label>'; }).join("") +
      '<div class="card" style="padding:12px"><div class="row" style="justify-content:space-between"><div><b>Farm GPS point</b><div class="small muted" id="gps-t">' +
      (rec.gps ? rec.gps.lat.toFixed(5) + ", " + rec.gps.lon.toFixed(5) + " · ±" + Math.round(rec.gps.accuracy_m || 0) + " m" : "Stand at the farm entrance and capture") + '</div></div>' +
      '<button class="btn primary" id="gps">Capture GPS</button></div>' + (window.isSecureContext ? "" : '<div class="note warn small" style="margin-top:8px">GPS needs a secure connection. Open the app on <b>localhost</b>, or start it with <span class="mono">--https</span> to use a phone.</div>') + "</div>";
    document.getElementById("region").value = rec.location.region || "";
    function fillLists() {
      var node = opts.admin_tree;
      levels.forEach(function (_, i) {
        var dl = document.getElementById("dl" + i);
        dl.innerHTML = Object.keys(node || {}).sort().map(function (n) { return '<option value="' + esc(n) + '">'; }).join("");
        node = node ? node[val("lv" + i)] : null;
      });
    }
    fillLists();
    levels.forEach(function (_, i) { document.getElementById("lv" + i).oninput = fillLists; });
    document.getElementById("region").onchange = function () { collect(); rec.location.region = val("region"); render(); };
    document.getElementById("gps").onclick = function () {
      if (!navigator.geolocation) { M.toast("This device has no GPS", true); return; }
      document.getElementById("gps-t").textContent = "Getting a fix…";
      navigator.geolocation.getCurrentPosition(function (p) {
        rec.gps = { lat: p.coords.latitude, lon: p.coords.longitude, accuracy_m: p.coords.accuracy };
        document.getElementById("gps-t").textContent = rec.gps.lat.toFixed(5) + ", " + rec.gps.lon.toFixed(5) + " · ±" + Math.round(p.coords.accuracy) + " m" +
          (p.coords.accuracy > opts.limits.max_pin_accuracy_m ? " (weak signal, try again in the open)" : "");
      }, function (e) { document.getElementById("gps-t").textContent = "GPS failed: " + e.message; }, { enableHighAccuracy: true, timeout: 20000, maximumAge: 0 });
    };
    collect = function () {
      rec.location.region = val("region");
      rec.location.admin = levels.map(function (lv, i) { return { level_name: lv, name: val("lv" + i) }; }).filter(function (a) { return a.name; });
    };
  }

  function stepLand(el) {
    var f = rec.farm;
    el.innerHTML = '<label class="field"><span>Main crop</span><select id="crop">' + opts.crops.map(function (c) { return '<option value="' + esc(c.code) + '">' + esc(c.name) + "</option>"; }).join("") + "</select></label>" +
      '<div class="grid g2" style="grid-template-columns:1fr 1fr">' + input("acres", "Area (acres)", f.area_acres, 'type="number" inputmode="decimal" step="0.01" min="0"') +
      input("plants", "No. of trees / plants", f.plants, 'type="number" inputmode="numeric" min="0"') + "</div>" +
      '<div class="field"><span>Intercrops</span>' + chips("inter", opts.intercrops, f.intercrops) + "</div>" +
      '<div class="field"><span>Irrigation source</span>' + chips("irr", opts.irrigation_sources, f.irrigation_sources) + "</div>";
    document.getElementById("crop").value = f.crop;
    bindChips(el);
    collect = function () { f.crop = val("crop"); f.area_acres = num("acres"); f.plants = num("plants"); f.intercrops = chipVals("inter"); f.irrigation_sources = chipVals("irr"); };
  }

  function stepPractices(el) {
    var f = rec.farm;
    el.innerHTML = toggle("soil", "Soil test done", f.soil_tested) + toggle("ins", "Crop insurance", f.insured) + toggle("kcc", "Kisan Credit Card (KCC)", f.kcc) +
      toggle("credit", "Availed farm credit", f.credit) + toggle("pmk", "PM-KISAN beneficiary", f.pm_kisan) +
      '<div class="field"><span>Main challenges</span>' + chips("chall", opts.challenges, f.challenges) + "</div>";
    bindChips(el);
    collect = function () {
      f.soil_tested = document.getElementById("soil").checked; f.insured = document.getElementById("ins").checked; f.kcc = document.getElementById("kcc").checked;
      f.credit = document.getElementById("credit").checked; f.pm_kisan = document.getElementById("pmk").checked; f.challenges = chipVals("chall");
    };
  }

  function stepSales(el) {
    var f = rec.farm;
    el.innerHTML = '<div class="field"><span>Sells areca as</span>' + chips("sale", [["processed", "Processed"], ["raw", "Raw"]], f.sale_type, true) + "</div>" +
      '<div class="field"><span>Main sales channel</span>' + chips("channel", opts.channels, f.channel, true) + "</div>" +
      input("yield", "Processed yield last season (quintals)", f.yield_qtl, 'type="number" inputmode="decimal" step="0.1" min="0"') +
      '<div class="field"><span>Survey status</span>' + chips("status", [["submitted", "Complete"], ["draft", "Incomplete (revisit)"]], f.survey_status, true) + "</div>";
    bindChips(el);
    collect = function () { f.sale_type = chipVals("sale")[0] || null; f.channel = chipVals("channel")[0] || null; f.yield_qtl = num("yield"); f.survey_status = chipVals("status")[0] || "submitted"; };
  }

  // ------------------------------------------------------------------ walk the perimeter
  function stepWalk(el) {
    var pts = rec.boundary ? rec.boundary.points.slice() : [];
    var method = rec.boundary ? rec.boundary.method : "walked";
    var watchId = null, paused = false, last = null;
    el.innerHTML = '<div class="note small"><span>Walk slowly along the farm boundary with the phone in hand. Points are recorded every few metres; poor GPS fixes (worse than ±' +
      opts.limits.max_point_accuracy_m + ' m) are ignored. Finish near where you started. On a computer, use <b>Tap on map</b>.</span></div>' +
      '<div class="seg" id="mode"><button data-m="walked" class="' + (method === "walked" ? "on" : "") + '">Walk with GPS</button><button data-m="tapped" class="' + (method === "tapped" ? "on" : "") + '">Tap on map</button></div>' +
      '<div id="wm" class="walkmap"></div>' +
      '<div class="walkstats"><div><b id="s-pts">0</b><span>Points</span></div><div><b id="s-per">0</b><span>Perimeter m</span></div><div><b id="s-area">0</b><span>Area ac</span></div><div><b id="s-acc">—</b><span>GPS ±m</span></div></div>' +
      '<div class="stack" id="checks"></div>' +
      '<div class="row" id="ctrl"></div>' +
      (rec.existing ? '<div class="small muted">Existing boundary shown dashed. A new walk replaces it only if it passes the checks.</div>' : "");
    map = L.map("wm", { zoomControl: true });
    L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", { maxZoom: 20, attribution: "Imagery © Esri" }).addTo(map);
    var line = L.polyline([], { color: "#C3ABEA", weight: 4 }).addTo(map);
    var poly = L.polygon([], { color: "#C3ABEA", weight: 1, fillOpacity: .15 }).addTo(map);
    var me = L.circleMarker([0, 0], { radius: 7, color: "#fff", fillColor: "#2563A8", fillOpacity: 1 });
    var start = rec.gps ? [rec.gps.lat, rec.gps.lon] : (pts[0] ? [pts[0].lat, pts[0].lon] : [14.0, 75.3]);
    map.setView(start, rec.gps || pts.length ? 18 : 9);
    var place = (rec.location.admin || []).slice(-1)[0];
    if (!rec.gps && !pts.length && place) {  // no GPS fix (e.g. on a computer): zoom to the village's known farms
      api("GET", "/map/farms?monitored_only=false&area=" + encodeURIComponent(place.name), undefined, { quiet: true }).then(function (fc) {
        if (!map || !fc.features.length) return;
        // median of the village's farm locations: robust to a few far-off GPS points
        var cs = fc.features.map(function (f) { var c = L.geoJSON(f).getBounds().getCenter(); return [c.lat, c.lng]; });
        function med(a) { a.sort(function (x, y) { return x - y; }); return a[Math.floor(a.length / 2)]; }
        map.setView([med(cs.map(function (c) { return c[0]; })), med(cs.map(function (c) { return c[1]; }))], 16);
      }).catch(function () {});
    }
    if (rec.existing && rec.existing.farm_id) {
      api("GET", "/farms/" + rec.existing.farm_id, undefined, { quiet: true }).then(function (f) {
        var g = f.boundary || f.monitor_geom;
        if (g) { var l = L.geoJSON(g, { style: { color: "#fff", dashArray: "6 6", weight: 2, fillOpacity: 0 } }).addTo(map); if (!pts.length) map.fitBounds(l.getBounds(), { maxZoom: 18 }); }
      }).catch(function () {});
    }

    function redraw() {
      var ll = pts.map(function (p) { return [p.lat, p.lon]; });
      line.setLatLngs(ll); poly.setLatLngs(ll.length >= 3 ? ll : []);
      var m = walkMetrics(pts);
      document.getElementById("s-pts").textContent = pts.length;
      document.getElementById("s-per").textContent = Math.round(m.perimeter);
      document.getElementById("s-area").textContent = m.area_ac.toFixed(2);
      var checks = [
        [pts.length >= 6, pts.length + " points (at least 6 needed)"],
        [m.gap != null && m.gap <= 25, m.gap == null ? "Return to the start to close the boundary" : "Distance back to start: " + Math.round(m.gap) + " m (closes automatically within 25 m)"],
      ];
      if (rec.farm.area_acres && m.area_ac) {
        var r = m.area_ac / rec.farm.area_acres;
        checks.push([r >= 0.25 && r <= 4, "Walked " + m.area_ac.toFixed(2) + " ac vs declared " + rec.farm.area_acres + " ac"]);
      }
      document.getElementById("checks").innerHTML = checks.map(function (c) { return '<div class="check ' + (c[0] ? "ok" : "bad") + '"><i>' + (c[0] ? "✓" : "!") + "</i>" + esc(c[1]) + "</div>"; }).join("");
      rec.boundary = pts.length ? { method: method, points: pts } : null;
    }
    function controls() {
      var c = document.getElementById("ctrl");
      if (method === "walked") {
        c.innerHTML = watchId == null ? '<button class="btn primary bigbtn" id="w-start">' + (pts.length ? "Continue walking" : "Start walking") + "</button>" :
          '<button class="btn" id="w-pause" style="flex:1">' + (paused ? "Resume" : "Pause") + '</button><button class="btn" id="w-pt" style="flex:1">Mark corner</button><button class="btn primary" id="w-stop" style="flex:1">Finish</button>';
      } else {
        c.innerHTML = '<div class="small muted" style="flex-basis:100%">Tap the farm corners on the map in order.</div>';
      }
      c.innerHTML += (pts.length ? '<button class="btn" id="w-undo">Undo last</button><button class="btn danger" id="w-clear">Clear</button>' : "");
      on("w-start", startWatch);
      on("w-stop", function () {  // take one fresh fix as the closing point: the last updates may still be in flight
        var b = document.getElementById("w-stop"); if (b) { b.disabled = true; b.textContent = "Closing…"; }
        navigator.geolocation.getCurrentPosition(function (pos) {
          if (pos.coords.accuracy <= opts.limits.max_point_accuracy_m) {
            addPoint({ lat: pos.coords.latitude, lon: pos.coords.longitude, accuracy_m: Math.round(pos.coords.accuracy * 10) / 10, t: pos.timestamp }, true);
          }
          stopWatch(); controls();
        }, function () { stopWatch(); controls(); }, { enableHighAccuracy: true, maximumAge: 0, timeout: 8000 });
      });
      on("w-pause", function () { paused = !paused; controls(); });
      on("w-pt", function () { if (last) { addPoint(last, true); } });
      on("w-undo", function () { pts.pop(); redraw(); controls(); });
      on("w-clear", function () { pts = []; redraw(); controls(); });
    }
    function on(id, f) { var e = document.getElementById(id); if (e) e.onclick = f; }
    function addPoint(p, force) {
      if (!force && pts.length) {
        var a = localXY([pts[pts.length - 1], p]);
        if (dist(a[0], a[1]) < opts.limits.min_point_spacing_m) return;
      }
      pts.push(p); redraw(); controls();
    }
    var wake = null;  // keep the screen on while walking (Screen Wake Lock API; Android WebView supports it)
    function keepAwake(on) {
      try {
        if (on && navigator.wakeLock && !wake) navigator.wakeLock.request("screen").then(function (w) { wake = w; }).catch(function () {});
        if (!on && wake) { wake.release(); wake = null; }
      } catch (e) { wake = null; }
    }
    function startWatch() {
      keepAwake(true);
      if (!window.isSecureContext || !navigator.geolocation) { M.toast("GPS needs HTTPS or localhost. Use Tap on map, or start the server with --https.", true); return; }
      paused = false;
      watchId = navigator.geolocation.watchPosition(function (pos) {
        var p = { lat: pos.coords.latitude, lon: pos.coords.longitude, accuracy_m: Math.round(pos.coords.accuracy * 10) / 10, t: pos.timestamp };
        last = p;
        me.setLatLng([p.lat, p.lon]).addTo(map); map.panTo([p.lat, p.lon]);
        document.getElementById("s-acc").textContent = Math.round(p.accuracy_m);
        if (!paused && p.accuracy_m <= opts.limits.max_point_accuracy_m) addPoint(p);
      }, function (e) { M.toast("GPS: " + e.message, true); }, { enableHighAccuracy: true, maximumAge: 0, timeout: 30000 });
      walk = { stop: stopWatch };
      controls();
    }
    function stopWatch() { keepAwake(false); if (watchId != null) navigator.geolocation.clearWatch(watchId); watchId = null; walk = null; }
    map.on("click", function (e) { if (method === "tapped") addPoint({ lat: e.latlng.lat, lon: e.latlng.lng, accuracy_m: null, t: Date.now() }, true); });
    el.querySelectorAll("#mode button").forEach(function (b) {
      b.onclick = function () { stopWatch(); method = b.dataset.m; el.querySelectorAll("#mode button").forEach(function (x) { x.classList.toggle("on", x === b); }); redraw(); controls(); };
    });
    setTimeout(function () { map.invalidateSize(); if (pts.length) map.fitBounds(poly.getBounds().isValid() ? poly.getBounds() : line.getBounds(), { maxZoom: 19 }); }, 50);
    redraw(); controls();
    collect = function () { stopWatch(); rec.boundary = pts.length ? { method: method, points: pts } : null; };
  }
  function stopWalk() { if (walk) walk.stop(); }
  function stopWalkMapOnly() { stopWalk(); if (map) { map.remove(); map = null; } }

  // ------------------------------------------------------------------ review & submit
  function stepReview(el) {
    var f = rec.farmer, fm = rec.farm, m = rec.boundary ? walkMetrics(rec.boundary.points) : null;
    function row(k, v) { return "<dt>" + esc(k) + "</dt><dd>" + esc(v == null || v === "" ? "—" : v) + "</dd>"; }
    el.innerHTML = '<div class="card"><dl class="kv">' + row("Farmer", f.name) + row("ID", rec.external_id || "(generated on submit)") + row("Gender / age", [f.gender, f.age].filter(Boolean).join(" / ")) +
      row("Mobile", f.phone) + row("Society / FPO", f.society) + row("Consent", f.consent ? "Yes" : "No") +
      row("Location", (rec.location.admin || []).map(function (a) { return a.name; }).join(" › ")) + row("GPS", rec.gps ? rec.gps.lat.toFixed(5) + ", " + rec.gps.lon.toFixed(5) + " (±" + Math.round(rec.gps.accuracy_m || 0) + " m)" : "") +
      row("Crop", fm.crop) + row("Area", fm.area_acres != null ? fm.area_acres + " acres" : "") + row("Trees", fm.plants) + row("Intercrops", fm.intercrops.join(", ")) +
      row("Irrigation", fm.irrigation_sources.join(", ")) + row("Schemes", [fm.soil_tested && "Soil test", fm.insured && "Insurance", fm.kcc && "KCC", fm.credit && "Credit", fm.pm_kisan && "PM-KISAN"].filter(Boolean).join(", ")) +
      row("Challenges", fm.challenges.join(", ")) + row("Sells", fm.sale_type) + row("Channel", fm.channel) + row("Yield", fm.yield_qtl != null ? fm.yield_qtl + " qtl" : "") +
      row("Boundary", m ? rec.boundary.points.length + " points · " + m.area_ac.toFixed(2) + " ac · " + rec.boundary.method : "Not walked (farm monitored from GPS point only)") + "</dl></div>" +
      '<div class="note small">On submit the server checks the boundary (at least 6 points, closed, not crossing itself) and decides whether the farm can be monitored by satellite.</div>' +
      '<div id="result"></div>';
    collect = function () {};
  }

  async function submitRecord(r, quiet) {
    if (!navigator.onLine) { saveDraft(); M.toast("Offline: saved as draft. Submit when back online.", true); return; }
    var body = { external_id: r.external_id || null, farmer: Object.assign({}, r.farmer, { phone: r.farmer.phone || null, society: r.farmer.society || null }),
      location: r.location, farm: r.farm, gps: r.gps, boundary: r.boundary };
    var res = await api("POST", "/field/registrations", body, { quiet: quiet });
    if (quiet) return res;
    dropDraft(r.local_id);
    var b = res.boundary;
    var out = document.getElementById("result");
    var tier = { polygon: "Monitored by satellite using the walked boundary", pin: "Monitored from the GPS point (lower confidence). Walk the boundary to improve.", none: "Not monitored yet: needs a valid boundary or an accurate GPS point." }[res.monitor_tier];
    out.innerHTML = '<div class="card stack"><h2>' + (res.created ? "Farmer registered" : "Farm updated") + '</h2><div>ID <b class="mono">' + esc(res.external_id) + "</b></div>" +
      (b ? '<div class="note ' + (b.status === "valid" ? "good" : "crit") + '"><span><b>Boundary ' + esc(b.status) + "</b>" + (b.area_acres ? " · " + b.area_acres.toFixed(2) + " acres" : "") +
        " · " + b.points_kept + " of " + b.points_raw + " points used" + (b.issues.length ? "<br>" + b.issues.map(esc).join("<br>") : "") + (b.warnings.length ? "<br>" + b.warnings.map(esc).join("<br>") : "") + "</span></div>" : "") +
      '<div class="note ' + (res.monitor_tier === "none" ? "warn" : "") + '">' + esc(tier) + "</div>" +
      '<div class="row"><a class="btn" href="' + M.url("/#/plot/" + res.farm_id) + '" target="_blank" rel="noopener">Open in console</a><button class="btn primary" id="again">Register another farmer</button></div></div>';
    document.getElementById("submit").disabled = true;
    document.getElementById("again").onclick = function () { rec = blank(); step = 0; render(); };
    out.scrollIntoView({ behavior: "smooth" });
    return res;
  }

  function validate(id) {
    if (id === "farmer" && !rec.farmer.name) return "Enter the farmer's name";
    if (id === "farmer" && rec.farmer.phone && !/^\+?\d{10,15}$/.test(rec.farmer.phone)) return "Mobile number should be 10–15 digits";
    if (id === "location" && !rec.location.region) return "Choose a region";
    return null;
  }

  // ------------------------------------------------------------------ boot
  async function boot() {
    var theme = M.store("madhyast.theme"); if (theme) document.documentElement.dataset.theme = theme;
    if (!M.session) { await M.renderLogin(root, "Madhyast Field", "Farmer registration & boundary walk"); return; }
    opts = await api("GET", "/field/options");
    window.addEventListener("online", function () { if (step === 0 && !rec) home(); });
    window.addEventListener("offline", function () { M.toast("You are offline. Work is saved as drafts.", true); });
    var m = location.hash.match(/edit=([^&]+)/);
    if (m) await loadExisting(decodeURIComponent(m[1])); else home();
  }
  boot();
})();
