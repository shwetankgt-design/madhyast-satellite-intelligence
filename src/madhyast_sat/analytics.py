"""Baselines (each farm's own normal) and rule calibration (precision / recall from field truth)."""

from datetime import date, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Programme
from .rules.governance import live_sets, load_doc

_IN_PROGRAMME = ("f.monitoring_enabled and (cast(:regions as text[]) is null or f.region_code = any(:regions)) "
                 "and (cast(:crops as text[]) is null or f.crop_code = any(:crops))")
_BASELINE_SQL = f"""
    insert into farm_baseline (farm_id, index_code, period, mean, sd, n, computed_at)
    select s.farm_id, s.index_code, ((extract(doy from s.obs_date)::int - 1) / :pd) as period,
           avg(s.mean), stddev_samp(s.mean), count(*), now()
    from farm_index_stat s
    join farm_observation o on o.id = s.observation_id
    join farm f on f.id = s.farm_id
    where {_IN_PROGRAMME} and o.valid_pixels >= :min_px and s.mean is not null
      and s.obs_date >= (:cutoff)::date - make_interval(years => :years) and s.obs_date < :cutoff
    group by 1, 2, 3
"""  # noqa: S608 (constant fragments only; every value is a bound parameter)


def compute_baselines(session: Session, years: int = 5, exclude_recent_days: int = 120) -> dict:
    """Mean/SD per farm, index and season period from past observations, per programme (each programme's engine
    sets the period length). The most recent `exclude_recent_days` are left out so a developing problem does not
    drag its own baseline down. Works for any hemisphere: periods are day-of-year bins of the farm's own history."""
    cutoff = date.today() - timedelta(days=exclude_recent_days)
    out = {}
    for rs in live_sets(session):
        prog = session.get(Programme, rs.programme_code)
        period_days = load_doc(rs).engine.baseline_period_days
        params = {"pd": period_days, "min_px": get_settings().min_farm_pixels, "cutoff": cutoff, "years": years,
                  "regions": prog.regions or None, "crops": prog.crops or None}
        session.execute(text("delete from farm_baseline where farm_id in "  # noqa: S608 (constant fragment)
                             f"(select id from farm f where {_IN_PROGRAMME})"), params)
        res = session.execute(text(_BASELINE_SQL), params)
        out[rs.programme_code] = {"rows": res.rowcount, "period_days": period_days}
    return {"history_before": cutoff.isoformat(), "programmes": out}


def calibration(session: Session, start: date, end: date) -> list[dict]:
    rows = session.execute(text("""
        with v as (
          select a.rule_code, date_trunc('month', fv.observed_at)::date as month, fv.outcome
          from field_validation fv join alert a on a.id = fv.alert_id
          where fv.observed_at::date between :start and :end
        ),
        missed as (
          select sr.rule_code, date_trunc('month', sr.observed_at)::date as month, count(*) as n
          from scouting_report sr
          where sr.observed_at::date between :start and :end
            and not exists (select 1 from alert a where a.farm_id = sr.farm_id and a.rule_code = sr.rule_code
                            and a.first_fired_at between sr.observed_at - interval '21 days' and sr.observed_at)
          group by 1, 2
        ),
        agg as (
          select rule_code, month, count(*) as checked,
                 count(*) filter (where outcome = 'confirmed') as confirmed,
                 count(*) filter (where outcome = 'partial') as partial,
                 count(*) filter (where outcome = 'not_found') as not_found
          from v group by 1, 2
        )
        select coalesce(agg.rule_code, missed.rule_code) as rule_code, coalesce(agg.month, missed.month) as month,
               coalesce(checked, 0) as checked, coalesce(confirmed, 0) as confirmed, coalesce(partial, 0) as partial,
               coalesce(not_found, 0) as not_found, coalesce(missed.n, 0) as missed
        from agg full outer join missed on missed.rule_code = agg.rule_code and missed.month = agg.month
        order by 1, 2
    """), {"start": start, "end": end}).mappings().all()
    threshold = get_settings().calibration_review_precision
    out = []
    for r in rows:
        tp = r["confirmed"] + 0.5 * r["partial"]
        precision = tp / (tp + r["not_found"]) if tp + r["not_found"] else None
        recall = tp / (tp + r["missed"]) if tp + r["missed"] else None
        out.append({**dict(r), "month": r["month"].isoformat(),
                    "precision": round(precision, 3) if precision is not None else None,
                    "recall": round(recall, 3) if recall is not None else None,
                    "needs_review": precision is not None and precision < threshold})
    return out
