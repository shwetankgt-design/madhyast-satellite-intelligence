"""Command line entry points. In GCP: `api` runs on Cloud Run; `worker --drain` and `scheduler-tick` run as
Cloud Run Jobs triggered by Cloud Scheduler."""

import json
from datetime import date
from pathlib import Path

import typer
from sqlalchemy import select

from .config import get_settings
from .db import session_scope
from .logging import configure_logging

app = typer.Typer(no_args_is_help=True, help="Madhyast Satellite Intelligence")


@app.callback()
def _init():
    configure_logging(get_settings().log_level)


@app.command()
def api(host: str = "0.0.0.0", port: int = 8080, workers: int = 2,  # noqa: S104 (container binds all interfaces)
        ssl_certfile: str | None = None, ssl_keyfile: str | None = None):
    """Run the HTTP API, the web console (/) and the field app (/field)."""
    import uvicorn

    uvicorn.run("madhyast_sat.api.app:app", host=host, port=port, workers=workers, proxy_headers=True,
                forwarded_allow_ips="*", log_config=None, ssl_certfile=ssl_certfile, ssl_keyfile=ssl_keyfile)


@app.command()
def worker(drain: bool = typer.Option(False, help="Exit when the queue is empty"),
           kinds: str | None = typer.Option(None, help="Comma-separated job kinds"),
           max_jobs: int | None = None):
    """Process queued jobs."""
    from .jobs.worker import run_worker

    n = run_worker(drain=drain, kinds=kinds.split(",") if kinds else None, max_jobs=max_jobs)
    typer.echo(f"processed {n} jobs")


@app.command("scheduler-tick")
def scheduler_tick():
    """Enqueue due schedules (call every few minutes)."""
    from .jobs.worker import scheduler_tick as tick

    with session_scope() as s:
        typer.echo(json.dumps({"enqueued": tick(s)}))


@app.command()
def seed(areca: bool = typer.Option(False, help="Also create the Shivamogga arecanut programme and rule pack"),
         survey: Path = typer.Option(None, exists=True, help="Madhyast farmers.json survey extract (implies --areca)")):
    """Load index definitions, the crop library and schedules; optionally the arecanut programme and survey."""
    from .seed import import_survey, seed_areca, seed_config

    with session_scope() as s:
        out = {"config": seed_config(s)}
        if areca or survey:
            out["areca"] = seed_areca(s)
        typer.echo(json.dumps(out))
    if survey:
        with session_scope() as s:
            typer.echo(json.dumps({"survey": import_survey(s, survey)}, default=str))


@app.command("import-farms")
def import_farms(path: Path = typer.Argument(..., exists=True, help="GeoJSON FeatureCollection")):
    """Create/update farms anywhere in the world from GeoJSON (Polygon = boundary, Point = GPS pin)."""
    from .registry import import_geojson

    with session_scope() as s:
        r = import_geojson(s, None, json.loads(path.read_text()))
        typer.echo(json.dumps({"created": r.created, "updated": r.updated, "boundary_rejected": r.boundary_rejected,
                               "by_tier": r.by_tier, "rejected": r.rejected[:20]}, default=str))


@app.command("load-boundaries")
def load_boundaries(country: str, level: int, path: Path = typer.Argument(..., exists=True)):
    """Load the boundary master for one level (1 state, 2 district, 3 village). Load higher levels first."""
    from . import geomaster

    with session_scope() as s:
        typer.echo(json.dumps(geomaster.load(s, country.upper(), level, path)))


@app.command()
def ingest(collection: str = "sentinel-2-l2a", start: str | None = None, end: str | None = None,
           region: str | None = typer.Option(None, help="One region code; default every enabled region"),
           reason: str = typer.Option("CLI request", help="Kept in the audit trail")):
    """Open a data pull (catch-up from the watermark when no dates are given). A worker runs its search parts."""
    from .ingest.pulls import create_pull, serialize

    with session_scope() as s:
        pull = create_pull(s, collection=collection, region_code=region,
                           start=date.fromisoformat(start) if start else None,
                           end=date.fromisoformat(end) if end else None,
                           mode="range" if start and end else "incremental", trigger="api", reason=reason)
        typer.echo(json.dumps(serialize(pull), default=str))


@app.command()
def evaluate(as_of: str | None = None, programme: str | None = None):
    """Run the live rule set of every programme (or one) now."""
    from .rules.runner import LIVE_RUN_MAX_AGE_DAYS, run_evaluation, too_old_for_live_run

    day = date.fromisoformat(as_of) if as_of else date.today()
    if too_old_for_live_run(day):
        raise typer.BadParameter(f"live runs are limited to the last {LIVE_RUN_MAX_AGE_DAYS} days; use simulation "
                                 "(POST /v1/rule-sets/{id}/simulate) for history", param_hint="--as-of")
    with session_scope() as s:
        runs = run_evaluation(s, day, "cli", None, programme)
        typer.echo(json.dumps([{"run_id": r.id, "rule_set_id": r.rule_set_id, "farms": r.farms_evaluated,
                                "stats": r.stats} for r in runs]))


@app.command("create-user")
def create_user(subject: str, name: str = "", roles: str = "viewer", email: str | None = None,
                areas: str | None = typer.Option(None, help="Admin area names the user covers (any level)"),
                regions: str | None = typer.Option(None, help="Region codes the user covers"),
                phone: str | None = None):
    """Create or update a user (roles comma-separated). Use this to bootstrap the first admin."""
    from .models import AppUser
    from .security import ROLES

    role_list = [r.strip() for r in roles.split(",") if r.strip()]
    bad = set(role_list) - set(ROLES)
    if bad:
        raise typer.BadParameter(f"unknown roles {bad}")
    with session_scope() as s:
        u = s.scalar(select(AppUser).where(AppUser.subject == subject)) or AppUser(subject=subject)
        u.name, u.roles, u.email, u.phone = name or u.name, role_list, email or u.email, phone or u.phone
        if areas or regions:
            u.territory = {"areas": [t.strip() for t in (areas or "").split(",") if t.strip()],
                           "regions": [t.strip() for t in (regions or "").split(",") if t.strip()]}
        s.add(u)
        s.flush()
        typer.echo(json.dumps({"id": u.id, "subject": u.subject, "roles": u.roles}))


@app.command("dev-token")
def dev_token(subject: str, name: str = "", hours: int = 12):
    """Issue a local HS256 token (local/test environments only)."""
    from .security import issue_local_token

    typer.echo(issue_local_token(subject, name, hours=hours))


if __name__ == "__main__":
    app()
