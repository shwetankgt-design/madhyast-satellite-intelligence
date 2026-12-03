"""Programme insights computed from real observations: farm health status, farmer labels, risk score, clusters,
supply at risk, coverage funnel, data readiness, command-centre KPIs, pipeline quality and calibration summary.

Definitions follow the Satellite Intelligence design (FR-SAT-06/07/14/15, X-01, X-12, X-14, X-15):
- Label status per index: Act if z vs similar farms <= -2 (>= +2 for the water signal), Monitor if <= -1, else Healthy.
- Farm status: worst label; Act also when an open high-severity crop action exists.
- Risk 0-100 = 45% anomaly + 20% persistence + 20% area affected + 15% supply weight, x1.1 for matching survey
  context (pest & disease reported for crop issues, no irrigation for water issues).
shortcut: computed on request from the latest observations (fine for thousands of farms); materialise into a nightly
table when a programme passes ~20k farms."""

from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .geo import ACRE_HA
from .models import (
    OPEN_ALERT_STATUSES,
    Alert,
    Crop,
    Farm,
    FarmCellGrid,
    Farmer,
    FarmObservation,
    FieldValidation,
    Programme,
    RuleRun,
    RuleSet,
    Scene,
    Society,
)
from .rules.evaluator import canopy_threshold
from .rules.governance import get_live, live_sets, load_doc, programmes_for_farm
from .rules.loader import build_contexts

LABELS = [  # (key, farmer label, index, plain meaning, high values are bad)
    ("plant_health", "Plant Health", "NDRE", "Early stress signal", False),
    ("crop_vigour", "Crop Vigour", "NDVI", "Overall canopy strength", False),
    ("leaf_water", "Leaf Water", "NDMI", "Water in the leaves", False),
    ("ground_cover", "Ground Cover", "FVC", "Canopy cover of the plot", False),
    ("moisture_stress", "Moisture Stress", "NDWI", "Too dry or waterlogged", True),
]
ISSUE_BY_INDEX = {"NDRE": "Early stress", "NDVI": "Canopy decline", "GNDVI": "Nitrogen stress", "NDMI": "Water stress",
                  "NDWI": "Waterlogging", "FVC": "Canopy cover loss"}
WATER_ISSUES = {"Water stress", "Waterlogging"}
INDICES = ("NDVI", "NDRE", "GNDVI", "NDMI", "NDWI", "FVC")
DEFAULT_YIELD_QTL_PER_HA = 20.0


def label_status(z: float | None, high_bad: bool = False) -> str | None:
    if z is None:
        return None
    s = -z if high_bad else z
    return "Act" if s <= -2 else "Monitor" if s <= -1 else "Healthy"


_RANK = {None: -1, "Healthy": 0, "Monitor": 1, "Act": 2}


def farm_health(session: Session, programme_code: str | None = None, farm_ids: list[int] | None = None,
                as_of: date | None = None) -> list[dict]:
    """One record per monitored farm (of each live programme) with labels, status, issue, risk and evidence."""
    as_of = as_of or date.today()
    out: list[dict] = []
    sets = [get_live(session, programme_code)] if programme_code else live_sets(session)
    seen: set[int] = set()
    open_crop = defaultdict(list)
    for a in session.scalars(select(Alert).where(Alert.status.in_(OPEN_ALERT_STATUSES), Alert.farm_id.is_not(None))):
        open_crop[a.farm_id].append(a)
    crops = {c.code: c for c in session.scalars(select(Crop))}
    for rs in [s for s in sets if s is not None]:
        doc = load_doc(rs)
        prog = session.get(Programme, rs.programme_code)
        ctxs = build_contexts(session, as_of, doc.engine, farm_ids, programme=prog)
        stale_days = doc.engine.stale_after_days
        farms = {f.id: f for f in session.scalars(select(Farm).where(Farm.id.in_([c.farm_id for c in ctxs])))}
        orgs = dict(session.execute(select(Farm.id, Society.name).join(Farmer, Farmer.id == Farm.farmer_id)
                                    .outerjoin(Society, Society.id == Farmer.society_id)
                                    .where(Farm.id.in_(list(farms)))).all())
        names = dict(session.execute(select(Farm.id, Farmer.name).join(Farmer, Farmer.id == Farm.farmer_id)
                                     .where(Farm.id.in_(list(farms)))).all())
        for c in ctxs:
            if c.farm_id in seen:
                continue
            seen.add(c.farm_id)
            f = farms[c.farm_id]
            rec = _farm_record(c, f, crops.get(f.crop_code), open_crop.get(f.id, []), stale_days, as_of,
                               canopy_threshold(c, doc.engine))
            rec.update({"programme": rs.programme_code, "farmer": names.get(f.id), "organisation": orgs.get(f.id)})
            out.append(rec)
    supplies = sorted(r["supply_qtl"] for r in out if r["supply_qtl"])
    p90 = supplies[int(0.9 * (len(supplies) - 1))] if supplies else 1.0
    for r in out:
        r["risk"] = _risk(r, p90)
    return out


def _farm_record(ctx, f: Farm, crop: Crop | None, open_items: list[Alert], stale_days: int, as_of: date,
                 canopy_min: float | None = None) -> dict:
    latest, z_peer, z_own = {}, {}, {}
    last_day = None
    for idx in INDICES:
        pts = [p for p in ctx.series.get(idx, []) if p.valid_fraction >= 0.3 and p.stats.get("mean") is not None]
        if not pts:
            continue
        p = pts[-1]
        latest[idx] = p.stats["mean"]
        last_day = max(last_day, p.day) if last_day else p.day
        co = ctx.cohort.get((idx, p.day, "mean"))
        if co and co.n >= 3:
            z_peer[idx] = round((p.stats["mean"] - co.mean) / max(co.sd, 0.01), 2)
        period = (p.day.timetuple().tm_yday - 1) // 16
        b = ctx.baselines.get((idx, period))
        if b and b.n >= 3:
            z_own[idx] = round((p.stats["mean"] - b.mean) / max(b.sd or 0, 0.01), 2)
    labels = []
    for key, name, idx, meaning, high_bad in LABELS:
        z = z_own.get(idx, z_peer.get(idx))
        labels.append({"key": key, "label": name, "index": idx, "meaning": meaning, "value": latest.get(idx),
                       "z": z, "status": label_status(z, high_bad)})
    status = max((lb["status"] for lb in labels), key=lambda s: _RANK[s], default=None)
    crop_items = [a for a in open_items if a.item_type == "crop"]
    if any(a.severity >= 3 and a.priority == "high" for a in crop_items):
        status = "Act"
    # most anomalous index decides the issue (water signal counts when it is high)
    anomaly_idx, anomaly = None, 0.0
    for idx, z in z_peer.items():
        a = z if idx == "NDWI" else -z
        if a > anomaly:
            anomaly_idx, anomaly = idx, a
    issue = crop_items[0].title if crop_items else (ISSUE_BY_INDEX.get(anomaly_idx) if anomaly >= 1 else None)
    persistence = 0
    if anomaly_idx:
        for p in reversed([p for p in ctx.series.get(anomaly_idx, []) if p.valid_fraction >= 0.3]):
            co = ctx.cohort.get((anomaly_idx, p.day, "mean"))
            if not co or co.n < 3 or p.stats.get("mean") is None:
                break
            z = (p.stats["mean"] - co.mean) / max(co.sd, 0.01)
            if (z if anomaly_idx == "NDWI" else -z) >= 1:
                persistence += 1
            else:
                break
    no_canopy = canopy_min is not None and ctx.attrs.get("canopy_ndvi") is not None and \
        ctx.attrs["canopy_ndvi"] < canopy_min
    if no_canopy:  # the mapped spot is not crop canopy: crop signals are meaningless until the location is fixed
        status, issue, anomaly, persistence = "None", "Verify location (no crop canopy)", 0.0, 0
        for lb in labels:
            lb["status"] = None
    age = (as_of - last_day).days if last_day else None
    yld = ctx.attrs.get("custom.yield_qtl")
    per_ha = ((crop.profile or {}).get("yield_qtl_per_ha", DEFAULT_YIELD_QTL_PER_HA) if crop
              else DEFAULT_YIELD_QTL_PER_HA)
    supply = float(yld) if yld else (f.area_ha or 0) * per_ha
    return {
        "farm_id": f.id, "external_id": f.external_id, "region": f.region_code, "crop": f.crop_code,
        "admin": f.admin_path, "taluk": ctx.attrs.get("taluk") or ctx.attrs.get("admin2"),
        "village": ctx.attrs.get("village") or ctx.attrs.get("admin3"), "tier": f.monitor_tier,
        "area_ha": f.area_ha, "obs_date": last_day, "data_age_days": age,
        "stale": age is None or age > stale_days, "values": latest, "z_peer": z_peer, "z_own": z_own,
        "labels": labels, "status": status or "None", "issue": issue, "issue_index": anomaly_idx,
        "anomaly": round(anomaly, 2), "persistence": persistence, "supply_qtl": round(supply, 1),
        "survey_signal": _survey_signal(ctx.attrs), "irrigated": ctx.attrs.get("irrigated"),
        "location_check": no_canopy, "canopy_ndvi": ctx.attrs.get("canopy_ndvi"),
        "open_items": [{"id": a.id, "title": a.title, "status": a.status, "type": a.item_type} for a in open_items],
        "gps": None,
    }


def _survey_signal(attrs: dict) -> str:
    out = []
    if "Pest & disease" in (attrs.get("custom.challenges") or []):
        out.append("Reported pest & disease")
    if attrs.get("irrigated") is False:
        out.append("No irrigation")
    return "; ".join(out)


def _risk(r: dict, supply_p90: float) -> int:
    if r["location_check"] or (r["status"] in ("Healthy", "None") and not r["open_items"]):
        return 0
    anomaly = min(1.0, r["anomaly"] / 4)
    pers = min(1.0, r["persistence"] / 3)
    area = r.get("area_share", min(1.0, r["anomaly"] / 3))
    supply = min(1.0, (r["supply_qtl"] or 0) / max(supply_p90, 1))
    score = 100 * (0.45 * anomaly + 0.2 * pers + 0.2 * area + 0.15 * supply)
    sig = r["survey_signal"]
    if ("No irrigation" in sig and r["issue"] in WATER_ISSUES) or \
            ("pest" in sig and r["issue"] not in WATER_ISSUES and r["issue"]):
        score *= 1.1
    return int(min(100, round(score)))


def exceptions(session: Session, programme: str | None, taluk: str | None, society: str | None,
               issue: str | None, top: int, farm_ids: list[int] | None = None) -> dict:
    recs = [r for r in farm_health(session, programme, farm_ids) if r["risk"] > 0]
    for r in recs:
        r["area_hit_ha"] = _area_hit(session, r)
    if taluk:
        recs = [r for r in recs if r["taluk"] == taluk]
    if society:
        recs = [r for r in recs if r["organisation"] == society]
    if issue:
        recs = [r for r in recs if r["issue"] == issue]
    recs.sort(key=lambda r: -r["risk"])
    groups = defaultdict(list)
    for r in recs:
        if r["risk"] >= 35 and r["village"]:
            groups[(r["village"], r["issue"])].append(r)
    clusters = sorted(({"village": v, "issue": i, "farms": len(rs), "farm_ids": [x["farm_id"] for x in rs],
                        "mean_risk": round(sum(x["risk"] for x in rs) / len(rs))}
                       for (v, i), rs in groups.items() if len(rs) >= 3), key=lambda c: -c["farms"])
    return {"kpis": {"flagged": len(recs), "act": sum(r["status"] == "Act" for r in recs),
                     "risk_60_plus": sum(r["risk"] >= 60 for r in recs), "clusters": len(clusters),
                     "supply_at_risk_qtl": round(sum(r["supply_qtl"] for r in recs if r["status"] == "Act"))},
            "farms": recs[:top], "clusters": clusters, "supply_by_society": supply_at_risk(recs),
            "issues": sorted({r["issue"] for r in recs if r["issue"]}),
            "societies": sorted({r["organisation"] for r in recs if r["organisation"]}),
            "taluks": sorted({r["taluk"] for r in recs if r["taluk"]})}


def supply_at_risk(recs: list[dict]) -> list[dict]:
    by = Counter()
    for r in recs:
        if r["status"] == "Act":
            by[r["organisation"] or "Not a society member"] += r["supply_qtl"]
    return [{"organisation": k, "qtl": round(v)} for k, v in by.most_common()]


def _area_hit(session: Session, r: dict) -> float | None:
    """Area of the farm whose latest cells sit well below the farm-level peer value for the issue index."""
    idx = r.get("issue_index")
    if not idx or r.get("values", {}).get(idx) is None:
        return None
    g = session.scalar(select(FarmCellGrid).where(FarmCellGrid.farm_id == r["farm_id"])
                       .order_by(FarmCellGrid.obs_date.desc()).limit(1))
    if not g or idx not in g.values:
        return None
    vals = [v for v in g.values[idx] if v is not None]
    if not vals:
        return None
    m = sum(vals) / len(vals)
    sd = (sum((v - m) ** 2 for v in vals) / len(vals)) ** 0.5
    thr = m - max(sd, 0.02) if idx != "NDWI" else m + max(sd, 0.02)
    hit = sum(1 for v in vals if (v > thr if idx == "NDWI" else v < thr))
    share = hit / len(vals)
    r["area_share"] = round(share, 2)
    return round(share * (r["area_ha"] or len(vals) * g.res_m ** 2 / 1e4), 2)


def crop_verification(recs: list[dict], session: Session) -> list[dict]:
    """FR-SAT-09 (basic): canopy consistent with the declared crop. The S1+S2 classifier is phase 2."""
    crops = {c.code: c for c in session.scalars(select(Crop))}
    out = []
    for r in recs:
        c = crops.get(r["crop"])
        ndvi = r["values"].get("NDVI")
        if not c or c.canopy_ndvi_min is None or ndvi is None:
            continue
        ok = ndvi >= c.canopy_ndvi_min
        if not ok:
            out.append({"farm_id": r["farm_id"], "external_id": r["external_id"], "farmer": r["farmer"],
                        "village": r["village"], "declared": c.name, "observed": "No crop canopy (NDVI "
                        f"{ndvi:.2f} < {c.canopy_ndvi_min})", "finding": "Location or crop mismatch",
                        "route": "Data steward: verify GPS / re-walk"})
    return out


# ---------------------------------------------------------------- overview (Today / Command centre)


def overview(session: Session, programme: str | None) -> dict:
    recs = farm_health(session, programme)
    by_status = Counter(r["status"] for r in recs)
    by_taluk: dict[str, Counter] = defaultdict(Counter)
    by_org: dict[str, Counter] = defaultdict(Counter)
    for r in recs:
        by_taluk[r["taluk"] or "—"][r["status"]] += 1
        by_org[r["organisation"] or "Not a society member"][r["status"]] += 1
    q = select(Alert).where(Alert.status.in_(OPEN_ALERT_STATUSES))
    if programme:
        q = q.where(Alert.programme_code == programme)
    open_items = list(session.scalars(q))
    now = datetime.now(UTC)
    ages = [r["data_age_days"] for r in recs if r["data_age_days"] is not None]
    last_s2 = session.scalar(select(func.max(FarmObservation.obs_date))
                             .where(FarmObservation.usable, FarmObservation.collection == "sentinel-2-l2a"))
    observed_last = session.scalar(select(func.count()).where(
        FarmObservation.obs_date == last_s2, FarmObservation.usable)) if last_s2 else 0
    return {
        "farms_monitored": len(recs), "observed_last_pass": observed_last, "last_pass": last_s2,
        "status": dict(by_status),
        "by_taluk": [{"taluk": k, **dict(v), "total": sum(v.values())} for k, v in sorted(by_taluk.items())],
        "by_organisation": [{"organisation": k, **dict(v), "total": sum(v.values())}
                            for k, v in sorted(by_org.items(), key=lambda x: -sum(x[1].values()))],
        "freshness_median_days": median(ages) if ages else None,
        "stale_share": round(sum(1 for r in recs if r["stale"]) / len(recs), 2) if recs else None,
        "open_items": len(open_items),
        "attention": {
            "awaiting_approval": sum(a.status in ("new", "in_review") and a.requires_approval for a in open_items),
            "overdue": sum(a.status in ("approved", "in_field") and a.due_at and a.due_at < now for a in open_items),
            "boundary_walks_open": sum(a.item_type == "enrol" for a in open_items),
            "data_fixes_open": sum(a.item_type == "dq" for a in open_items),
            "escalated": sum(a.escalation_level > 0 for a in open_items),
        },
        "latency": latency(session),
        "follow_through": follow_through(session, programme),
        "signals": signals(session, programme),
    }


def latency(session: Session, n: int = 10) -> list[dict]:
    """X-01: hours from an image being found to advice being generated (rule run), for the last usable images."""
    scenes = session.execute(
        select(Scene.id, Scene.acquired_at, Scene.discovered_at, Scene.processed_at, Scene.platform)
        .where(Scene.status == "processed", Scene.collection == "sentinel-2-l2a")
        .order_by(Scene.acquired_at.desc()).limit(n)).all()
    out = []
    for sid, acq, disc, proc, plat in scenes:
        run = session.scalar(select(func.min(RuleRun.finished_at)).where(
            RuleRun.as_of >= acq.date(), RuleRun.finished_at >= proc)) if proc else None
        hours = round((run - disc).total_seconds() / 3600, 1) if run and disc else None
        out.append({"scene_id": sid, "acquired": acq, "platform": plat,
                    "found_to_processed_h": round((proc - disc).total_seconds() / 3600, 1) if proc else None,
                    "hours_to_action": hours, "within_24h": hours is not None and hours <= 24})
    return list(reversed(out))


def follow_through(session: Session, programme: str | None) -> list[dict]:
    """Share of approved crop actions verified within their window, by month (target 60%)."""
    q = select(Alert).where(Alert.item_type == "crop", Alert.status.notin_(("new", "in_review")))
    if programme:
        q = q.where(Alert.programme_code == programme)
    by: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for a in session.scalars(q):
        m = a.first_fired_at.strftime("%Y-%m")
        verified = next((e.at for e in a.events if e.event == "verified"), None)
        by[m][0] += 1
        if verified and a.due_at and verified <= a.due_at:
            by[m][1] += 1
    return [{"month": m, "approved": t, "verified_on_time": v, "share": round(v / t, 2) if t else None}
            for m, (t, v) in sorted(by.items())]


def signals(session: Session, programme: str | None, n: int = 12) -> list[dict]:
    q = (select(Alert).where(Alert.farm_id.is_not(None)).order_by(Alert.last_seen_at.desc()).limit(n))
    if programme:
        q = q.where(Alert.programme_code == programme)
    return [{"id": a.id, "title": a.title, "rule_code": a.rule_code, "status": a.status, "priority": a.priority,
             "farm": a.farm.external_id if a.farm else None, "obs_date": a.obs_date, "last_seen_at": a.last_seen_at,
             "why": (a.evidence or {}).get("summary", [])[:1]} for a in session.scalars(q)]


# ---------------------------------------------------------------- coverage & data readiness


def coverage(session: Session, region: str | None = None) -> dict:
    q = select(Farm, Farmer).join(Farmer, Farmer.id == Farm.farmer_id)
    if region:
        q = q.where(Farm.region_code == region)
    rows = session.execute(q).all()
    crops = {c.code: c for c in session.scalars(select(Crop))}
    orgs = dict(session.execute(select(Society.id, Society.name)).all())
    walks = {a.farm_id for a in session.scalars(select(Alert).where(
        Alert.item_type == "enrol", Alert.status.in_(OPEN_ALERT_STATUSES), Alert.farm_id.is_not(None)))}
    walk_areas = set(session.scalars(select(Alert.area_name).where(
        Alert.item_type == "enrol", Alert.status.in_(OPEN_ALERT_STATUSES), Alert.area_name.is_not(None))))
    funnel = Counter()
    tiers = defaultdict(lambda: [0, 0.0])
    villages: dict[tuple, dict] = {}
    checks: dict[str, list] = defaultdict(list)
    for f, fm in rows:
        acres = (f.area_ha or 0) / ACRE_HA
        funnel["surveyed"] += 1
        funnel["submitted"] += f.survey_status == "submitted"
        funnel["gps_point"] += f.gps is not None
        funnel["trusted_gps"] += f.gps_quality == "ok"
        funnel["boundary_walked"] += f.boundary_vertices > 0
        funnel["valid_boundary"] += f.boundary_status == "valid"
        funnel["monitored"] += f.monitoring_enabled
        tiers[f.monitor_tier][0] += 1
        tiers[f.monitor_tier][1] += acres
        vname = f.admin_name("village") or "Village not recorded"
        tname = f.admin_name("taluk") or "—"
        v = villages.setdefault((vname, tname), {"village": vname, "taluk": tname, "farmers": 0, "acres": 0.0,
                                                 "gps": 0, "walked": 0, "acres_not_zone": 0.0, "orgs": Counter(),
                                                 "farm_ids": [], "walk_requested": vname in walk_areas})
        v["farmers"] += 1
        v["acres"] += acres
        v["gps"] += f.gps_quality == "ok"
        v["walked"] += f.boundary_status == "valid"
        if f.monitor_tier != "polygon":
            v["acres_not_zone"] += acres
            v["farm_ids"].append(f.id)
        if fm.society_id:
            v["orgs"][orgs.get(fm.society_id)] += 1
        # X-15 data readiness checks
        item = {"farm_id": f.id, "external_id": f.external_id, "farmer": fm.name, "village": vname,
                "walk_requested": f.id in walks}
        if 3 <= f.boundary_vertices <= 5 and f.boundary_status != "valid":
            checks["boundary_3_to_5_points"].append(item)
        elif f.boundary_status == "rejected":
            checks["boundary_rejected_other"].append({**item, "detail": "; ".join(f.boundary_issues or [])[:160]})
        if f.survey_status == "draft":
            checks["survey_draft"].append(item)
        if f.gps_quality == "missing":
            checks["gps_missing"].append(item)
        elif f.gps_quality == "shared_point":
            checks["gps_shared_point"].append(item)
        c = crops.get(f.crop_code)
        rng = (c.profile or {}).get("density_per_ha") if c else None
        if rng and f.plants and f.area_ha:
            dens = f.plants / f.area_ha
            if not rng[0] <= dens <= rng[1]:
                checks["implausible_density"].append({**item, "detail": f"{dens / 2.471:.0f} plants per acre"})
        if f.boundary_area_ha and f.area_ha and abs(f.boundary_area_ha - f.area_ha) / f.area_ha > 0.10:
            checks["walked_vs_declared_gt_10pct"].append(
                {**item, "detail": f"walked {f.boundary_area_ha / ACRE_HA:.2f} ac vs declared {acres:.2f} ac"})
        if fm.age is None:
            checks["age_missing"].append(item)
    vill = sorted(villages.values(), key=lambda v: -v["acres_not_zone"])
    for v in vill:
        orgs_c = v.pop("orgs")
        v["main_society"] = orgs_c.most_common(1)[0][0] if orgs_c else None
        v["acres"] = round(v["acres"], 1)
        v["acres_not_zone"] = round(v["acres_not_zone"], 1)
    labels = {"boundary_3_to_5_points": "Boundary with 3–5 points (needs re-walk)",
              "boundary_rejected_other": "Boundary rejected (not closed or crossing)",
              "survey_draft": "Survey still in draft", "gps_missing": "No GPS point",
              "gps_shared_point": "GPS point shared by many farms (office location)",
              "implausible_density": "Implausible tree density", "walked_vs_declared_gt_10pct":
              "Walked area differs from declared by more than 10%", "age_missing": "Farmer age missing"}
    return {
        "funnel": [{"step": k, "farms": funnel[k]} for k in
                   ("surveyed", "submitted", "gps_point", "trusted_gps", "boundary_walked", "valid_boundary",
                    "monitored")],
        "tiers": [{"tier": k, "farms": v[0], "acres": round(v[1], 1)} for k, v in tiers.items()],
        "villages": vill,
        "readiness": [{"check": k, "label": labels[k], "count": len(v), "farms": v[:200]} for k, v in checks.items()],
    }


# ---------------------------------------------------------------- pipeline


def scene_flag(cloud: float | None, kind: str) -> str:
    if kind != "optical" or cloud is None:
        return "usable"
    return "usable" if cloud <= 40 else "partial" if cloud <= 70 else "cloudy"


def plot_flag(vf: float) -> str:
    return "usable" if vf >= 0.7 else "partial" if vf >= 0.3 else "cloudy"


def pipeline(session: Session) -> dict:
    scenes = session.scalars(select(Scene).order_by(Scene.acquired_at)).all()
    s2 = [s for s in scenes if s.collection == "sentinel-2-l2a"]
    farms_upd = dict(session.execute(select(FarmObservation.scene_id, func.count())
                                     .group_by(FarmObservation.scene_id)).all())
    lat = {x["scene_id"]: x["hours_to_action"] for x in latency(session, 400)}
    last = session.scalar(select(func.max(FarmObservation.obs_date)).where(
        FarmObservation.collection == "sentinel-2-l2a"))
    quality = Counter()
    if last:
        for (vf,) in session.execute(select(FarmObservation.valid_fraction).where(
                FarmObservation.obs_date == last, FarmObservation.collection == "sentinel-2-l2a")):
            quality[plot_flag(vf)] += 1
    by_date = {}
    for s in s2:
        d = s.acquired_at.date()
        if d not in by_date or (s.cloud_pct or 100) < (by_date[d]["cloud_pct"] or 100):
            by_date[d] = {"date": d, "cloud_pct": s.cloud_pct, "flag": scene_flag(s.cloud_pct, "optical")}
    radar_dates = sorted({s.acquired_at.date() for s in scenes if s.collection == "sentinel-1-rtc"})
    aoi = _aoi_masks(session)
    return {
        "kpis": {"scenes_s2": len(s2), "scenes_s1": len(scenes) - len(s2),
                 "usable_passes": sum(1 for v in by_date.values() if v["flag"] == "usable"),
                 "passes": len(by_date), "last_usable_image": last,
                 "days_since_last_image": (date.today() - last).days if last else None,
                 "farm_observations": session.scalar(select(func.count()).select_from(FarmObservation)),
                 "cell_grids": session.scalar(select(func.count()).select_from(FarmCellGrid))},
        "cloud_by_pass": list(by_date.values()), "radar_dates": radar_dates,
        "plot_quality_last_pass": {"date": last, **dict(quality)},
        "scenes": [{"id": s.id, "acquired_at": s.acquired_at, "platform": s.platform, "collection": s.collection,
                    "tile_id": s.tile_id, "cloud_pct": s.cloud_pct, "provider": s.provider, "status": s.status,
                    "flag": scene_flag(s.cloud_pct, "optical" if s.collection == "sentinel-2-l2a" else "sar"),
                    "farms_updated": farms_upd.get(s.id, 0), "hours_to_action": lat.get(s.id),
                    "steps": (s.properties or {}).get("steps"), "reason": s.status_reason}
                   for s in reversed(scenes)],
        "aoi_masks": aoi,
        "archive": {"scenes_catalogued": len(scenes),
                    "history_from": scenes[0].acquired_at.date() if scenes else None,
                    "raw_storage": "Not copied: pixels are read on demand from the public Sentinel archives "
                                   "(Planetary Computer / AWS), which keep the full history",
                    "derived": "Per-farm statistics and 10 m cell grids in PostgreSQL"},
    }


def _aoi_masks(session: Session) -> list[dict]:
    rows = session.execute(select(Farm.admin_path, Farm.area_ha, Farm.monitoring_enabled)).all()
    levels: dict[str, dict] = defaultdict(lambda: {"units": set(), "farms": 0, "acres": 0.0})
    for path, ha, mon in rows:
        if not mon:
            continue
        for a in path or []:
            lv = levels[a["level_name"]]
            lv["units"].add(a["name"])
            lv["farms"] += 1
            lv["acres"] += (ha or 0) / ACRE_HA
    out = [{"level": "programme", "units": session.scalar(select(func.count()).select_from(Programme)),
            "farms": sum(1 for r in rows if r[2]), "acres": round(sum((r[1] or 0) for r in rows if r[2]) / ACRE_HA, 1)}]
    out += [{"level": k, "units": len(v["units"]), "farms": v["farms"], "acres": round(v["acres"], 1)}
            for k, v in levels.items()]
    return out


# ---------------------------------------------------------------- calibration summary


def calibration_summary(session: Session, programme: str) -> dict:
    from .analytics import calibration

    rs = get_live(session, programme)
    start = date.today() - timedelta(days=365)
    rows = calibration(session, start, date.today())
    by_rule: dict[str, dict] = defaultdict(lambda: Counter())
    for r in rows:
        for k in ("checked", "confirmed", "partial", "not_found", "missed"):
            by_rule[r["rule_code"]][k] += r[k]
    doc = load_doc(rs) if rs else None
    drafts = list(session.scalars(select(RuleSet).where(RuleSet.programme_code == programme,
                                                        RuleSet.status.in_(("draft", "in_review", "approved")))))
    table = []
    for rule in (doc.rules if doc else []):
        c = by_rule.get(rule.code, Counter())
        tp = c["confirmed"] + 0.5 * c["partial"]
        prec = tp / (tp + c["not_found"]) if tp + c["not_found"] else None
        rec = tp / (tp + c["missed"]) if tp + c["missed"] else None
        changed = [d.label for d in drafts if any(x.code == rule.code and x.definition != next(
            (y.definition for y in rs.rules if y.code == rule.code), None) for x in d.rules)]
        table.append({"rule_code": rule.code, "name": rule.name, "checked": c["checked"],
                      "precision": round(prec, 2) if prec is not None else None,
                      "recall": round(rec, 2) if rec is not None else None,
                      "proposed_change": ", ".join(changed) or None,
                      "status": "Review" if prec is not None and prec < 0.65 else
                      ("OK" if prec is not None else "No field checks yet")})
    checked = sum(c["checked"] for c in by_rule.values())
    tp = sum(c["confirmed"] + 0.5 * c["partial"] for c in by_rule.values())
    fp = sum(c["not_found"] for c in by_rule.values())
    high_items = session.scalar(select(func.count()).where(Alert.priority == "high", Alert.programme_code == programme))
    high_checked = session.scalar(select(func.count(func.distinct(FieldValidation.alert_id))).join(
        Alert, Alert.id == FieldValidation.alert_id).where(Alert.priority == "high",
                                                           Alert.programme_code == programme))
    today = date.today()
    next_june = date(today.year + (today >= date(today.year, 6, 1)), 6, 1)
    return {
        "kpis": {"rule_set": rs.label if rs else None, "activated_at": rs.activated_at if rs else None,
                 "checked": checked, "precision": round(tp / (tp + fp), 2) if tp + fp else None,
                 "high_priority_checked_share": round(high_checked / high_items, 2) if high_items else None,
                 "rules_to_review": sum(1 for t in table if t["status"] == "Review")},
        "rules": table, "monthly": rows,
        "timeline": [{"when": f"Mar–Apr {next_june.year}", "what": "Back-test on last season's field checks"},
                     {"when": f"May {next_june.year}", "what": "Agronomy review and two-person approval"},
                     {"when": next_june.isoformat(), "what": "New rules live before the monsoon"}],
    }


def programmes_for(session: Session, farm: Farm) -> list[str]:
    return [p.code for p in programmes_for_farm(session, farm.region_code, farm.crop_code)]
