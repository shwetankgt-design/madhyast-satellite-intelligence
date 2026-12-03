"""Daily weather from NASA POWER (no account, no key). One request per 0.5 degree weather cell, not per farm.
Fields: PRECTOTCORR rain (mm/day), RH2M relative humidity (%), T2M_MAX / T2M_MIN (deg C)."""

from datetime import date, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..logging import log
from ..models import Farm, WeatherCell, WeatherDaily

URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
FIELDS = {"PRECTOTCORR": "rain_mm", "RH2M": "rh_mean", "T2M_MAX": "t_max", "T2M_MIN": "t_min"}
FILL = -999.0


def fetch_cell(client: httpx.Client, cell: WeatherCell, start: date, end: date) -> list[dict]:
    r = client.get(URL, params={
        "parameters": ",".join(FIELDS), "community": "AG", "latitude": cell.lat, "longitude": cell.lon,
        "start": start.strftime("%Y%m%d"), "end": end.strftime("%Y%m%d"), "format": "JSON",
    })
    r.raise_for_status()
    params = r.json()["properties"]["parameter"]
    days = sorted(set().union(*(params[p].keys() for p in FIELDS)))
    rows = []
    for d in days:
        row = {"cell_id": cell.id, "day": datetime.strptime(d, "%Y%m%d").date(), "source": "nasa_power"}
        for p, col in FIELDS.items():
            v = params[p].get(d)
            row[col] = None if v is None or v <= FILL else float(v)
        if any(row[c] is not None for c in FIELDS.values()):
            rows.append(row)
    return rows


def refresh(session: Session, days: int = 20, end: date | None = None) -> dict:
    end = end or date.today()
    start = end - timedelta(days=days)
    cells = list(session.scalars(
        select(WeatherCell).where(WeatherCell.id.in_(
            select(Farm.weather_cell_id).where(Farm.monitoring_enabled).distinct()))
    ))
    written = failed = 0
    with httpx.Client(timeout=60, headers={"User-Agent": "madhyast-satellite/1.0"}) as client:
        for cell in cells:
            try:
                rows = fetch_cell(client, cell, start, end)
            except httpx.HTTPError as e:
                log.warning("weather fetch failed", cell=cell.id, error=str(e))
                failed += 1
                continue
            if rows:
                stmt = insert(WeatherDaily).values(rows)
                session.execute(stmt.on_conflict_do_update(
                    index_elements=["cell_id", "day"],
                    set_={c: stmt.excluded[c] for c in (*FIELDS.values(), "source")},
                ))
                written += len(rows)
    if failed and failed == len(cells):
        raise RuntimeError(f"weather fetch failed for all {failed} cells")
    return {"cells": len(cells), "rows": written, "failed_cells": failed}
