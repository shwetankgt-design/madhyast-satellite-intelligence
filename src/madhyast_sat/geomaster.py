"""Country and boundary master data: search, boundary union, and the loader for open boundary files."""

import json
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, aliased

from .errors import Invalid, NotFound
from .models import Country, GeoArea

LEVELS = {1: "state", 2: "district", 3: "village"}


def countries(session: Session) -> list[dict]:
    loaded = set(session.scalars(select(GeoArea.country).distinct()))
    return [{"code": c.code, "name": c.name, "has_boundaries": c.code in loaded}
            for c in session.scalars(select(Country).order_by(Country.name))]


def search(session: Session, country: str, level: int, q: str = "", parent_id: int | None = None,
           limit: int = 30) -> list[dict]:
    """Name search within a level, with the parent names (district -> state) so duplicates can be told apart."""
    p, g = aliased(GeoArea), aliased(GeoArea)
    stmt = (select(GeoArea.id, GeoArea.name, p.id, p.name, g.name)
            .outerjoin(p, p.id == GeoArea.parent_id).outerjoin(g, g.id == p.parent_id)
            .where(GeoArea.country == country, GeoArea.level == level))
    if parent_id:
        stmt = stmt.where(GeoArea.parent_id == parent_id)
    if q:
        stmt = stmt.where(func.lower(GeoArea.name).contains(q.strip().lower(), autoescape=True))
        stmt = stmt.order_by(func.lower(GeoArea.name).startswith(q.strip().lower(), autoescape=True).desc())
    return [{"id": i, "name": n, "parent_id": pid, "parent": pn, "grandparent": gn}
            for i, n, pid, pn, gn in session.execute(stmt.order_by(GeoArea.name, p.name).limit(limit))]


def boundary(session: Session, ids: list[int]) -> dict:
    """One GeoJSON geometry covering the chosen areas."""
    if not ids:
        raise Invalid("choose at least one area")
    n, gj = session.execute(select(func.count(), func.ST_AsGeoJSON(func.ST_Multi(func.ST_Union(GeoArea.geom)), 6))
                            .where(GeoArea.id.in_(ids))).one()
    if n != len(set(ids)):
        raise NotFound("some of the chosen areas do not exist")
    return json.loads(gj)


def read_features(path: Path) -> Iterator[tuple[str, str]]:
    """(name, geometry JSON) from a geoBoundaries file, one feature per line: the village file is 460 MB, too big
    to json.load in a small container."""
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip().rstrip(",")
            if '"Feature"' in line and line.startswith("{") and '"FeatureCollection"' not in line:
                feat = json.loads(line)
                yield (feat["properties"]["shapeName"] or "").strip(), json.dumps(feat["geometry"])


def load(session: Session, country: str, level: int, path: Path) -> dict:
    """Replace one level for a country. A child's parent is the area one level up that contains it."""
    if level not in LEVELS:
        raise Invalid("level must be 1, 2 or 3")
    session.execute(text("delete from geo_area where country = :c and level = :l"), {"c": country, "l": level})
    session.execute(text("create temp table if not exists geo_in (name text, gj text) on commit drop"))
    session.execute(text("truncate geo_in"))
    cur = session.connection().connection.cursor()
    with cur.copy("copy geo_in (name, gj) from stdin") as copy:
        for row in read_features(path):
            copy.write_row(row)
    loaded = session.execute(text("""
        insert into geo_area (country, level, name, geom)
        select :c, :l, left(coalesce(nullif(name, ''), '(unnamed)'), 200),
               ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(gj), 4326)), 3))
        from geo_in"""), {"c": country, "l": level}).rowcount
    if not loaded:
        raise Invalid(f"no features found in {path.name}; expected a geoBoundaries GeoJSON file")
    orphans = 0
    if level > 1:
        session.execute(text("""
            update geo_area c set parent_id = p.id from geo_area p
            where c.country = :c and c.level = :l and p.country = :c and p.level = :l - 1
              and ST_Contains(p.geom, ST_PointOnSurface(c.geom))"""), {"c": country, "l": level})
        orphans = session.execute(text(
            "select count(*) from geo_area where country = :c and level = :l and parent_id is null"),
            {"c": country, "l": level}).scalar()
    return {"level": LEVELS[level], "loaded": loaded, "without_parent": orphans}
