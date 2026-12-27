/* Production outlook: the plot intelligence signals turned into volumes a buyer can plan on. */
(function () {
  "use strict";
  var C = window.MC, api = C.api, esc = C.esc, fd = C.fd, fn = C.fn, pill = C.pill, table = C.table;
  var READY = {
    secure: { label: "Ready to plan", act: "Plan purchase", kind: "good", color: "--good", text: "Crop on track. Use the low estimate for commitments." },
    inspect: { label: "Check first", act: "Visit, then buy", kind: "warn", color: "--warn", text: "Weaker crop, or no similar farms to compare with. Visit before agreeing volume." },
    at_risk: { label: "At risk", act: "Do not commit", kind: "crit", color: "--crit", text: "Strong stress signal. Keep out of the plan until a field check." },
    unconfirmed: { label: "Not confirmed", act: "Confirm location", kind: "", color: "--muted", text: "No crop seen at the recorded location. Left out of the forecast." },
  };
  var KEYS = Object.keys(READY);
  var GROUPS = { village: "Village", taluk: "Taluk", society: "Society" }, NO_SOCIETY = "Not a society member";
  function sum(rows, k) { return rows.reduce(function (t, r) { return t + (r[k] || 0); }, 0); }
  function of(rows, ready) { return rows.filter(function (r) { return r.readiness === ready; }); }
  function pct(x) { var p = Math.round(x * 100); return (p > 0 ? "+" : p < 0 ? "−" : "") + Math.abs(p) + "%"; }
  function vol(q) { return fn(Math.round(q)); }
  function versus(r) { return r.expected != null && r.survey_yield ? r.expected - r.survey_yield : null; }
  function qd(x) { var t = fn(Math.abs(x), 1); return (t === "0" || t === "0.0" ? "" : x > 0 ? "+" : "−") + t; }
  function nf(n) { return fn(n) + (n === 1 ? " farm" : " farms"); }
  function sw(c) { return '<i class="sw" style="background:var(' + c + ')"></i>'; }
  function place(r, by) { return r[by] || (by === "society" ? NO_SOCIETY : "Not recorded"); }
  function opts(vals, all, cur) {
    return '<option value="">' + all + "</option>" + vals.map(function (x) { return '<option value="' + esc(x) + '"' + (x === cur ? " selected" : "") + ">" + esc(x) + "</option>"; }).join("");
  }
  function why(r) {
    if (r.readiness === "unconfirmed") return r.obs_date ? "No crop canopy at the recorded location" : "No clear image yet";
    var w = [];
    if (r.issue && r.readiness !== "secure") w.push(r.issue);
    if (r.readiness === "inspect" && r.status === "None") w.push("No similar farms to compare with");
    if (r.season_change != null && Math.abs(r.season_change) >= 0.03) w.push("Crop strength " + pct(r.season_change) + " on last year");
    return w.join("; ") || "In line with last year and similar farms";
  }

  C.register("outlook", async function (v) {
    var d = await api("GET", "/outlook" + C.qs({ programme: C.state.programme }));
    if (!d.farms.length || !d.crops.length) { v.innerHTML = '<div class="empty">No monitored farms yet. The outlook starts once farms have a usable location and clear images.</div>'; return; }
    var S = { crop: d.crops[0].code, taluk: "", society: "", form: "", ready: "", by: "village", all: false, target: "", risky: false };
    var A = d.assumptions, map = null, layer = null;

    function base() {
      return d.farms.filter(function (r) {
        return r.crop === S.crop && (!S.taluk || r.taluk === S.taluk) && (!S.society || place(r, "society") === S.society) && (!S.form || r.form === S.form);
      });
    }
    function uniq(k) { return Array.from(new Set(d.farms.filter(function (r) { return r.crop === S.crop; }).map(function (r) { return k === "society" ? place(r, k) : r[k]; }).filter(Boolean))).sort(); }
    function grouped(rows, by) {
      var g = {};
      rows.forEach(function (r) { var k = place(r, by); (g[k] = g[k] || []).push(r); });
      return Object.keys(g).map(function (k) {
        var rs = g[k];
        return { name: k, farms: rs.length, expected: sum(rs, "expected"), low: sum(rs, "low"), high: sum(rs, "high"), rows: rs,
          safe: sum(of(rs, "secure"), "low"), check: sum(of(rs, "inspect"), "low"), normal: sum(rs.filter(function (r) { return r.expected != null; }), "normal") };
      }).sort(function (a, b) { return b.expected - a.expected; });
    }
    var crop = function () { return d.crops.filter(function (c) { return c.code === S.crop; })[0]; };

    v.innerHTML = C.head("Production outlook", "How much crop to expect this harvest, where it is, and how much of it you can safely plan to buy. Volumes in quintals (100 kg).",
      '<button class="btn" id="ol-csv">Download (CSV)</button>') +
      '<div class="filters" id="ol-filters"></div><div id="ol-top" class="grid" aria-live="polite"></div>' +
      '<div class="grid g2"><div class="card"><div class="card-head"><div><h2>Crop strength against last year</h2><p>Satellite view of the same farms in the same month, 2 years compared</p></div></div><div id="ol-season"></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>Harvest timing</h2><p>From the crop calendar for the region</p></div></div><div id="ol-harvest"></div></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>Plan a purchase</h2><p>Enter the volume you need. The plan fills it from the places with the most dependable supply, using low estimates.</p></div></div>' +
      '<div class="filters"><label class="field"><span>Volume needed (quintals)</span><input id="ol-target" type="number" min="1" step="10" inputmode="numeric" placeholder="e.g. 500"></label>' +
      '<label class="row small" style="min-height:36px"><input type="checkbox" id="ol-risky" style="width:auto;min-height:0"> Include farms that need a visit first</label></div><div id="ol-plan" style="margin-top:12px" aria-live="polite"></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>Where the supply is</h2><p id="ol-where"></p></div><div class="right"><div class="seg" id="ol-by">' +
      Object.keys(GROUPS).map(function (k) { return '<button data-v="' + k + '"' + (k === S.by ? ' class="on"' : "") + ">" + GROUPS[k] + "</button>"; }).join("") + "</div></div></div>" +
      '<div class="grid g2"><div id="ol-groups" style="min-width:0"></div><div style="min-width:0"><div id="ol-map" class="map" style="height:400px"></div><div class="legend" style="margin-top:8px"><span>Circle size: expected volume, by village (positions rounded to about 1 km)</span></div></div></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>Where these farmers sell today</h2><p>Who you would buy through or compete with, from the farmer survey</p></div></div><div id="ol-channels"></div></div>' +
      '<div class="card"><div class="card-head"><div><h2>Farms behind the forecast</h2><p id="ol-farms-sub"></p></div></div><div id="ol-farms"></div></div>' +
      '<details class="help"><summary>How the forecast is made, and its limits</summary><div class="help-body" id="ol-method"></div></details>';

    function filters() {
      document.getElementById("ol-filters").innerHTML =
        (d.crops.length > 1 ? '<label class="field"><span>Crop</span><select data-k="crop">' + d.crops.map(function (c) { return '<option value="' + esc(c.code) + '"' + (c.code === S.crop ? " selected" : "") + ">" + esc(c.name) + "</option>"; }).join("") + "</select></label>" : "") +
        '<label class="field"><span>Taluk</span><select data-k="taluk">' + opts(uniq("taluk"), "All taluks", S.taluk) + "</select></label>" +
        '<label class="field"><span>Society</span><select data-k="society">' + opts(uniq("society"), "All societies", S.society) + "</select></label>" +
        '<label class="field"><span>Sold as</span><select data-k="form"><option value="">Processed and raw</option><option value="processed"' + (S.form === "processed" ? " selected" : "") + '>Processed</option><option value="raw"' + (S.form === "raw" ? " selected" : "") + ">Raw</option></select></label>";
      document.querySelectorAll("#ol-filters select").forEach(function (s) {
        s.onchange = function () { S[s.dataset.k] = s.value; S.all = false; if (s.dataset.k === "crop") { S.taluk = S.society = ""; filters(); } draw(); };
      });
    }

    function top(rows) {
      var live = rows.filter(function (r) { return r.expected != null; }), exp = sum(live, "expected"), lo = sum(live, "low"), hi = sum(live, "high"), norm = sum(live, "normal");
      var max = Math.max(hi, norm, 1) * 1.04, at = function (x) { return (100 * x / max).toFixed(1) + "%"; };
      var sec = of(rows, "secure"), ins = of(rows, "inspect"), risk = of(rows, "at_risk"), un = of(rows, "unconfirmed");
      var reg = d.registered.filter(function (r) { return r.crop === S.crop; })[0], filtered = S.taluk || S.society || S.form;
      var hiShare = exp ? sum(live.filter(function (r) { return r.confidence !== "low"; }), "expected") / exp : 0;
      document.getElementById("ol-top").innerHTML =
        '<div class="card ol-hero"><div><div class="head-label">Expected this harvest</div><div class="big">' + vol(exp) + "<small>quintals · " + fn(exp / 10, 0) + " tonnes</small></div>" +
        '<div class="small muted">' + (norm ? pct(exp / norm - 1) + " against a normal season, from " + live.length + " satellite-checked farms" : "No confirmed farms in this selection") + "</div>" +
        (norm ? '<div class="ol-range" role="img" aria-label="Low ' + vol(lo) + ", expected " + vol(exp) + ", high " + vol(hi) + ", normal season " + vol(norm) + ' quintals"><div class="band" style="left:' + at(lo) + ";width:" + at(hi - lo) + '"></div><div class="mark" style="left:' + at(exp) + '"></div><div class="norm" style="left:' + at(norm) + '"><span>Normal season ' + vol(norm) + "</span></div></div>" +
          '<div class="row small" style="justify-content:space-between"><span>Low <b>' + vol(lo) + "</b></span><span>Expected <b>" + vol(exp) + "</b></span><span>High <b>" + vol(hi) + "</b></span></div>" : "") +
        '</div><div><div class="head-label">What this means for buying</div><ul>' +
        "<li><i style='background:var(--good)'></i><span><b>Plan on up to " + vol(sum(sec, "low")) + " quintals now.</b> This is the low estimate from " + nf(sec.length) + " with the crop on track.</span></li>" +
        (ins.length ? "<li><i style='background:var(--warn)'></i><span><b>Visit before agreeing another " + vol(sum(ins, "expected")) + " quintals.</b> It comes from " + nf(ins.length) + " with a weaker crop, or with no similar farms to compare with.</span></li>" : "") +
        (risk.length ? "<li><i style='background:var(--crit)'></i><span><b>Keep " + vol(sum(risk, "expected")) + " quintals out of the plan.</b> It comes from " + nf(risk.length) + " under strong stress.</span></li>" : "") +
        (un.length ? "<li><i style='background:var(--muted)'></i><span><b>" + vol(sum(un, "normal")) + " quintals are not counted.</b> The satellite sees no crop at the recorded location of " + nf(un.length) + ".</span></li>" : "") +
        "</ul></div></div>" +
        '<div class="ol-tiles">' + KEYS.map(function (k) {
          var rs = of(rows, k);
          return '<button class="ol-tile" data-k="' + k + '" aria-pressed="' + (S.ready === k) + '" style="--c:var(' + READY[k].color + ')"><b>' + READY[k].label + '</b><span class="v">' + vol(sum(rs, k === "unconfirmed" ? "normal" : "expected")) + '</span><span class="small muted">' + nf(rs.length) + " · " + READY[k].text + "</span></button>";
        }).join("") + "</div>" +
        '<div class="note warn"><span><b>Use as a guide, not a contract figure.</b> The forecast has not yet been checked against weighed harvests. ' +
        (reg && !filtered ? "It covers " + live.length + " of " + fn(reg.farms) + " registered farms, about " + Math.max(1, Math.round(100 * norm / Math.max(reg.normal, 1))) + "% of their normal volume (" + vol(reg.normal) + " quintals). The rest have no usable location yet. " : "") +
        Math.round(100 * hiShare) + "% of the expected volume has medium or high confidence.</span></div>";
      document.querySelectorAll(".ol-tile").forEach(function (b) { b.onclick = function () { S.ready = S.ready === b.dataset.k ? "" : b.dataset.k; S.all = false; draw(); document.querySelector('.ol-tile[data-k="' + b.dataset.k + '"]').focus(); }; });
    }

    function season() {
      var ms = d.months.filter(function (m) { return m.crop === S.crop; }), el = document.getElementById("ol-season");
      if (!ms.length) { el.innerHTML = '<div class="empty">Not enough clear images in both years to compare.</div>'; return; }
      var last = ms[ms.length - 1], diff = last.index - 100, name = function (m) { return new Date(m.month + "T00:00:00").toLocaleDateString("en-IN", { month: "short", year: "numeric" }); };
      el.innerHTML = '<p style="margin:0 0 8px"><b>' + (Math.abs(diff) < 3 ? "About the same as last year" : Math.abs(Math.round(diff)) + "% " + (diff < 0 ? "weaker" : "stronger") + " than last year") + "</b> in " + name(last) + ", the latest month with enough clear images.</p>" +
        '<div style="height:200px"><canvas id="ol-chart" role="img" aria-label="' + esc(ms.map(function (m) { return name(m) + " " + pct(m.index / 100 - 1); }).join(", ")) + '"></canvas></div><p class="small muted" style="margin:8px 0 0">All farms with a confirmed crop; the filters above do not change this chart. Differences under 3% can come from haze or the satellite itself.</p>';
      var mu = C.cssVar("--muted"), ln = C.cssVar("--line"), top = Math.max(10, Math.ceil(Math.max.apply(null, ms.map(function (m) { return Math.abs(m.index - 100); })) / 5) * 5);
      C.addChart(new Chart(document.getElementById("ol-chart"), { type: "bar",
        data: { labels: ms.map(function (m) { return [name(m), pct(m.index / 100 - 1)]; }), datasets: [{ data: ms.map(function (m) { return +(m.index - 100).toFixed(1); }), backgroundColor: ms.map(function (m) { return C.cssVar(m.index < 97 ? "--warn" : "--brand"); }), borderRadius: 4, maxBarThickness: 44 }] },
        options: { maintainAspectRatio: false, plugins: { legend: { display: false }, tooltip: { callbacks: { title: function (i) { return name(ms[i[0].dataIndex]); }, label: function (i) { return pct(i.raw / 100) + " on last year, " + ms[i.dataIndex].farms + " farms"; } } } },
          scales: { x: { ticks: { color: mu }, grid: { display: false } }, y: { min: -top, max: top, ticks: { color: mu, stepSize: 5, callback: function (t) { return t + "%"; } }, grid: { color: ln } } } } }));
    }

    function harvest() {
      document.getElementById("ol-harvest").innerHTML = d.harvest.filter(function (h) { return h.crop === S.crop; }).map(function (h) {
        return '<p style="margin:0"><b>' + (h.started ? h.days_left + " days left in the harvest window" : "Harvest starts in " + h.days_to_start + " days") + "</b></p>" +
          '<div class="ol-time" role="img" aria-label="' + Math.round(h.elapsed * 100) + '% of the harvest window has passed"><i style="width:' + Math.round(h.elapsed * 100) + '%"></i></div>' +
          '<div class="row small muted" style="justify-content:space-between"><span>' + fd(h.start) + "</span><span>" + fd(h.end) + "</span></div>" +
          '<p class="small" style="margin:14px 0 0">' + (h.started ? "Picking is under way, so some of the expected volume may already be sold. Ask the society what is still unsold before you fix a quantity." : "Agree volumes and visits before picking starts.") + "</p>";
      }).join("") || '<div class="empty">No harvest stage in the crop calendar for this region.</div>';
    }

    function plan(rows) {
      var el = document.getElementById("ol-plan"), need = Number(S.target);
      if (!(need > 0)) { el.innerHTML = '<div class="small muted">Up to ' + vol(sum(of(rows, "secure"), "low")) + " quintals can be planned now in this selection.</div>"; return; }
      var left = need, picks = grouped(rows, S.by).map(function (g) { return { name: g.name, cap: g.safe + (S.risky ? g.check : 0), farms: of(g.rows, "secure").length + (S.risky ? of(g.rows, "inspect").length : 0) }; })
        .filter(function (g) { return g.cap > 0; }).sort(function (a, b) { return b.cap - a.cap; }).filter(function (g) { if (left <= 0) return false; g.take = Math.min(left, g.cap); left -= g.take; return true; });
      var got = need - Math.max(0, left);
      el.innerHTML = '<div class="note ' + (left > 0.5 ? "warn" : "good") + '"><span><b>' + (left > 0.5 ? "Covers " + vol(got) + " of " + vol(need) + " quintals. Short by " + vol(left) + "." : "Your " + vol(need) + " quintals are covered.") + "</b> " +
        picks.length + " " + { village: "village", taluk: "taluk", society: "society group" }[S.by] + (picks.length === 1 ? "" : "s") + " to work with." + (left > 0.5 ? (S.risky ? " Look beyond the satellite-checked farms for the rest." : " Include farms that need a visit, or source the rest elsewhere.") : "") + "</span></div>" +
        '<div style="margin-top:10px">' + table([{ h: GROUPS[S.by], v: function (g) { return "<b>" + esc(g.name) + "</b>"; } }, { h: "Buy (quintals)", num: true, v: function (g) { return vol(g.take); } },
          { h: "Available, low estimate", num: true, v: function (g) { return vol(g.cap); } }, { h: "Farms", num: true, v: function (g) { return g.farms; } }], picks) + "</div>";
    }

    function supply(rows) {
      var big = rows.map(function (r) { return r.expected || 0; }).sort(function (a, b) { return b - a; }), all = sum(rows, "expected");
      document.getElementById("ol-where").textContent = "Expected volume and how much of it is ready to plan." + (rows.length > 10 && all ? " The 5 largest farms hold " + Math.round(100 * (big[0] + big[1] + big[2] + big[3] + big[4]) / all) + "% of it." : "");
      var gs = grouped(rows, S.by), max = Math.max.apply(null, [1].concat(gs.map(function (g) { return g.expected; })));
      document.getElementById("ol-groups").innerHTML = '<div class="legend" style="margin-bottom:8px">' + KEYS.slice(0, 3).map(function (k) { return "<span>" + sw(READY[k].color) + READY[k].label + "</span>"; }).join("") + '</div><div style="max-height:400px;overflow:auto">' +
        table([{ h: GROUPS[S.by], v: function (g) { return "<b>" + esc(g.name) + '</b><div class="small muted">' + nf(g.farms) + "</div>"; } },
          { h: "Expected", num: true, v: function (g) { return "<b>" + vol(g.expected) + '</b><div class="small muted">' + vol(g.low) + "–" + vol(g.high) + "</div>"; } },
          { h: "Readiness", v: function (g) { return '<div class="ol-bar" title="' + KEYS.slice(0, 3).map(function (k) { return READY[k].label + " " + vol(sum(of(g.rows, k), "expected")); }).join(", ") + '">' + KEYS.slice(0, 3).map(function (k) { var q = sum(of(g.rows, k), "expected"); return q ? '<i style="width:' + (100 * q / max) + "%;background:var(" + READY[k].color + ')"></i>' : ""; }).join("") + "</div>"; } },
          { h: "vs normal", num: true, v: function (g) { return g.normal ? pct(g.expected / g.normal - 1) : "—"; } }], gs) + "</div>";
      if (!map) map = C.newMap(document.getElementById("ol-map"));
      if (layer) layer.remove();
      var vs = grouped(rows.filter(function (r) { return r.lat != null && r.expected != null; }), "village"), top = Math.max.apply(null, [1].concat(vs.map(function (g) { return g.expected; })));
      layer = L.featureGroup(vs.map(function (g) {
        var safe = sum(of(g.rows, "secure"), "expected") / (g.expected || 1), c = of(g.rows, "at_risk").length ? "--crit" : safe >= 0.5 ? "--good" : "--warn";
        return L.circleMarker([sum(g.rows, "lat") / g.rows.length, sum(g.rows, "lon") / g.rows.length], { radius: 6 + 20 * Math.sqrt(g.expected / top), color: "#fff", weight: 1.5, fillColor: C.cssVar(c), fillOpacity: .75 })
          .bindTooltip("<b>" + esc(g.name) + "</b><br>" + vol(g.expected) + " quintals expected<br>" + Math.round(safe * 100) + "% ready to plan");
      })).addTo(map);
      if (vs.length) map.fitBounds(layer.getBounds(), { padding: [30, 30], maxZoom: 12 });
    }

    function channels(rows) {
      var g = {};
      rows.filter(function (r) { return r.expected != null; }).forEach(function (r) {
        var k = (r.channel || "Not recorded"); g[k] = g[k] || { name: k, farms: 0, processed: 0, raw: 0, other: 0 };
        g[k].farms++; g[k][r.form || "other"] += r.expected;
      });
      var cs = Object.keys(g).map(function (k) { g[k].total = g[k].processed + g[k].raw + g[k].other; return g[k]; }).sort(function (a, b) { return b.total - a.total; }), all = sum(cs, "total") || 1;
      document.getElementById("ol-channels").innerHTML = table([{ h: "Sells to", v: function (c) { return "<b>" + esc(c.name) + "</b>"; } }, { h: "Farms", num: true, v: function (c) { return c.farms; } },
        { h: "Processed", num: true, v: function (c) { return vol(c.processed); } }, { h: "Raw *", num: true, v: function (c) { return vol(c.raw); } },
        { h: "Share of volume", num: true, v: function (c) { return Math.round(100 * c.total / all) + "%"; } }], cs) +
        '<p class="small muted" style="margin:8px 0 0">* Most raw sellers did not report a yield. Their volume is estimated from farm area and shown as processed equivalent.</p>';
    }

    // The same steps as outlook.py estimate(), written out for one farm.
    function working(r) {
      var p1 = function (x) { return (x > 0 ? "+" : x < 0 ? "−" : "") + fn(Math.abs(x) * 100, 1) + "%"; };
      var bench = crop().benchmark, area = fn(r.area_ha, 3) + " ha × " + bench + " quintals per hectare", season = r.season_change;
      var applied = Math.min(A.season_cap[1], Math.max(A.season_cap[0], season || 0)), stress = A.stress[r.status] || 0;
      var names = { boundary: "walked boundary", "yield": "usable survey yield", image: "clear image in the last " + A.fresh_days + " days", last_year: "images from last year" };
      var gaps = Object.keys(names).filter(function (k) { return !r.evidence[k]; }), spread = A.range_base + A.range_per_gap * gaps.length;
      return [
        ["Starting volume", r.normal_source === "reported" ? "Yield the farmer reported for last season." :
          r.normal_source === "reported_implausible" ? "The survey says " + fn(r.survey_yield, 1) + " quintals, more than " + A.max_yield_factor + " times the benchmark for this area. Area is used instead: " + area + "." :
          "No yield in the survey, so area is used: " + area + ".", fn(r.normal, 1)],
        ["Season change", season == null ? "Not enough clear images in both years, so no change is applied." :
          "Crop strength is " + p1(season) + " on the same weeks last year." + (applied !== season ? " Counted as " + p1(applied) + ", the limit." : ""), qd(r.normal * applied)],
        ["Stress allowance", stress ? p1(stress) + ": " + (r.status === "Act" ? "strong stress signal" : "weaker than similar farms on the same image") + "." :
          r.status === "None" ? "None applied: no similar farms to compare with." : "None: in line with similar farms.", qd(r.normal * stress)],
        ["Expected", fn(r.normal, 1) + " quintals " + (r.change ? p1(r.change) : "with no change"), fn(r.expected, 1)],
        ["Range", "±" + Math.round(spread * 100) + "%: " + Math.round(A.range_base * 100) + "% for every farm" + (gaps.length ? ", plus " + Math.round(A.range_per_gap * 100) + "% for each missing item (" + gaps.map(function (k) { return names[k]; }).join(", ") + ")" : "") + ".", fn(r.low, 1) + "–" + fn(r.high, 1)],
      ];
    }
    function explain(r) {
      M.modal("<h2>How the expected volume was worked out</h2><p class=\"small muted\" style=\"margin:0\">" + esc([r.external_id, r.village, r.taluk].filter(Boolean).join(" · ")) + "</p>" +
        table([{ h: "Step", v: function (w) { return "<b>" + esc(w[0]) + "</b>"; } }, { h: "How", v: function (w) { return '<span class="small">' + esc(w[1]) + "</span>"; } },
          { h: "Quintals", num: true, v: function (w) { return '<span style="white-space:nowrap">' + (w[0] === "Expected" ? "<b>" + w[2] + "</b>" : w[2]) + "</span>"; } }], working(r)) +
        '<p class="small muted" style="margin:0">The percentages are expert assumptions, not yet checked against weighed harvests. Quintals are rounded, so steps can differ by 0.1.</p>' +
        '<div class="row" style="justify-content:flex-end"><button class="btn primary" data-close>Close</button></div>', function (m) { m.querySelector("[data-close]").focus(); });
    }

    function compared(fs) {
      var has = fs.filter(function (r) { return versus(r) != null; }), ok = has.filter(function (r) { return r.normal_source === "reported"; }), odd = has.length - ok.length;
      var s = sum(ok, "survey_yield"), e = sum(ok, "expected");
      if (!has.length) return "";
      return '<p class="small muted" style="margin:10px 0 0">' + (ok.length ? "<b>Survey against forecast, " + nf(ok.length) + ":</b> " + vol(s) + " quintals reported for last season, " + vol(e) + " expected now (" + pct(e / s - 1) + "). " : "") +
        (odd ? nf(odd) + " reported more than the farm area can plausibly give, so the forecast uses area instead and this total leaves them out. " : "") +
        "The forecast starts from the survey yield, so the difference shows this season’s crop condition. It does not prove that either figure is right.</p>";
    }

    function farms(rows) {
      var ord = { secure: 0, inspect: 1, at_risk: 2, unconfirmed: 3 }, fs = rows.filter(function (r) { return !S.ready || r.readiness === S.ready; })
        .sort(function (a, b) { return ord[a.readiness] - ord[b.readiness] || (b.expected || 0) - (a.expected || 0); });
      document.getElementById("ol-farms-sub").textContent = nf(fs.length) + (S.ready ? ", " + READY[S.ready].label.toLowerCase() : "") + ". Select an expected volume to see how it was worked out, or a farm to open its plot intelligence.";
      document.getElementById("ol-farms").innerHTML = table([{ h: "Farm", v: function (r) { return '<span class="mono">' + esc(r.external_id) + '</span><div class="small muted">' + esc([r.village, r.taluk].filter(Boolean).join(", ") || "—") + "</div>"; } },
        { h: "Survey yield, last season", num: true, v: function (r) { return r.survey_yield == null ? '<span class="small muted">Not reported</span>' : fn(r.survey_yield, 1); } },
        { h: "Expected", num: true, v: function (r) { return r.expected == null ? "—" : '<button class="ol-why" data-id="' + r.farm_id + '" aria-haspopup="dialog" aria-label="' + fn(r.expected, 1) + " quintals expected for " + esc(r.external_id) + '. Show how it was worked out">' + fn(r.expected, 1) + "</button>"; } },
        { h: "Expected vs survey", num: true, v: function (r) { var x = versus(r); return x == null ? "—" : qd(x) + '<div class="small muted">' + (r.normal_source === "reported_implausible" ? "Survey too high for area" : pct(r.expected / r.survey_yield - 1)) + "</div>"; } }, { h: "Range", num: true, v: function (r) { return r.expected == null ? "—" : '<span style="white-space:nowrap">' + fn(r.low, 1) + "–" + fn(r.high, 1) + "</span>"; } },
        { h: "What to do", v: function (r) { return pill(READY[r.readiness].act, READY[r.readiness].kind); } }, { h: "Why", v: function (r) { return '<span class="small">' + esc(why(r)) + "</span>"; } },
        { h: "Confidence", v: function (r) { return r.expected == null ? "—" : r.confidence[0].toUpperCase() + r.confidence.slice(1); } }, { h: "Last clear image", v: function (r) { return fd(r.obs_date); } }],
        S.all ? fs : fs.slice(0, 15), M.canScreen("plot") ? function (r) { return 'data-go="#/plot/' + r.farm_id + '"'; } : null) +
        compared(fs) + (fs.length > 15 && !S.all ? '<button class="btn" id="ol-all" style="margin-top:10px">Show all ' + fs.length + " farms</button>" : "");
      C.bindRowLinks(document.getElementById("ol-farms"));
      document.querySelectorAll(".ol-why").forEach(function (b) {
        b.onclick = function (e) { e.stopPropagation(); explain(fs.filter(function (r) { return String(r.farm_id) === b.dataset.id; })[0]); };
      });
      var b = document.getElementById("ol-all"); if (b) b.onclick = function () { S.all = true; farms(rows); };
    }

    function method() {
      var p = function (x) { return Math.round(Math.abs(x) * 100) + "%"; };
      document.getElementById("ol-method").innerHTML = [
        ["Normal volume", "The yield the farmer reported in the survey. If none was reported, or it is more than " + A.max_yield_factor + " times the benchmark, farm area × " + crop().benchmark + " quintals per hectare is used."],
        ["Season change", "Canopy strength (NDVI and NDRE) over the last " + A.window_days + " days, against the same weeks last year on the same farm. Limited to −" + p(A.season_cap[0]) + " and +" + p(A.season_cap[1]) + ", because a full canopy hides further gains."],
        ["Stress allowance", "−" + p(A.stress.Monitor) + " when the farm is weaker than similar farms on the same image, −" + p(A.stress.Act) + " under strong stress."],
        ["Low and high", "±" + p(A.range_base) + ", plus " + p(A.range_per_gap) + " for each missing item: walked boundary, reported yield, clear image in the last " + A.fresh_days + " days, images from last year. Totals add up every farm’s low or high, so they are cautious."],
        ["Confidence", "High: at most one of those items is missing. Medium: two. Low: three or four."],
        ["Limits", "The percentages are expert assumptions, not fitted to harvest weights. The satellite sees the canopy, not the nuts: it cannot see grade, moisture, picking losses, prices or stock already sold. Record weighed harvests this season to calibrate it."],
      ].map(function (i) { return "<div><b>" + i[0] + "</b>" + i[1] + "</div>"; }).join("");
    }

    function draw() { var rows = base(); top(rows); plan(rows); supply(rows); channels(rows); farms(rows); if (S.drawn !== S.crop) { S.drawn = S.crop; season(); harvest(); method(); } }

    document.querySelectorAll("#ol-by button").forEach(function (b) {
      b.onclick = function () { S.by = b.dataset.v; document.querySelectorAll("#ol-by button").forEach(function (x) { x.classList.toggle("on", x === b); }); var rows = base(); supply(rows); plan(rows); };
    });
    document.getElementById("ol-target").oninput = function (e) { S.target = e.target.value; plan(base()); };
    document.getElementById("ol-risky").onchange = function (e) { S.risky = e.target.checked; plan(base()); };
    document.getElementById("ol-csv").onclick = function () {
      var rows = base().filter(function (r) { return !S.ready || r.readiness === S.ready; }).map(function (r) {
        return { farm_id: r.external_id, village: r.village, taluk: r.taluk, society: r.society, sold_as: r.form, sells_to: r.channel, survey_yield_last_season_quintals: r.survey_yield, normal_quintals: r.normal, expected_quintals: r.expected, expected_minus_survey_quintals: versus(r) == null ? null : +versus(r).toFixed(2), low_quintals: r.low, high_quintals: r.high,
          readiness: READY[r.readiness].label, action: READY[r.readiness].act, reason: why(r), confidence: r.confidence, last_clear_image: r.obs_date, forecast_date: d.as_of };
      });
      if (!rows.length) { M.toast("No farms in this selection"); return; }
      M.csv("production-outlook-" + d.as_of + ".csv", rows);
    };
    filters(); draw();
  });
})();
