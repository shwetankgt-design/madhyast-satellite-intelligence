import time
import uuid
from pathlib import Path

import structlog
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import media as media_links
from ..config import get_settings
from ..db import session_scope
from ..errors import DomainError
from ..logging import configure_logging, log
from ..models import RuleSet
from .routers import alerts, config, farms, field, insights, ops, rules

PROBLEM = "application/problem+json"


def _problem(status: int, title: str, detail=None, request: Request | None = None) -> JSONResponse:
    body = {"type": "about:blank", "title": title, "status": status}
    if detail is not None:
        body["detail"] = detail
    if request is not None:
        body["instance"] = str(request.url.path)
        body["request_id"] = getattr(request.state, "request_id", None)
    return JSONResponse(body, status_code=status, media_type=PROBLEM)


def create_app() -> FastAPI:
    s = get_settings()
    configure_logging(s.log_level)
    if s.env in ("staging", "production") and not s.media_signing_key:
        raise RuntimeError("MSAT_MEDIA_SIGNING_KEY must be set in staging and production")
    app = FastAPI(
        title="Madhyast Satellite Intelligence API",
        version="1.0.0",
        description="Satellite crop monitoring for any region and any crop: pipeline, configurable rule engine "
                    "and alert workflow.",
        docs_url="/docs" if s.env != "production" else None,
    )
    app.add_middleware(GZipMiddleware, minimum_size=2000)
    # Bearer tokens, no cookies: credentialed CORS is not needed.
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=False,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["*"])

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("X-Request-Id") or uuid.uuid4().hex
        request.state.request_id = rid
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=rid)
        start = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Request-Id"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        if s.env in ("staging", "production"):
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if not request.url.path.startswith(("/v1", "/media")):
            response.headers["Cache-Control"] = "no-cache"  # always revalidate the web app (ETag), never serve stale JS
        log.info("request", method=request.method, path=request.url.path, status=response.status_code,
                 ms=round((time.perf_counter() - start) * 1000, 1))
        return response

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        return _problem(exc.status, exc.message, exc.details, request)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        resp = _problem(exc.status_code, str(exc.detail), None, request)
        if exc.headers:
            resp.headers.update(exc.headers)
        return resp

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        details = jsonable_encoder(exc.errors(), custom_encoder={Exception: str})
        return _problem(422, "request is invalid", details, request)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled error", error=str(exc))
        return _problem(500, "internal error", None, request)

    @app.get("/health", tags=["health"])
    def health():
        return {"status": "ok"}

    @app.get("/ready", tags=["health"])
    def ready():
        with session_scope() as session:
            session.execute(text("select 1"))
            live = dict(session.execute(select(RuleSet.programme_code, RuleSet.label)
                                        .where(RuleSet.status == "live")).all())
        return {"status": "ready", "live_rule_sets": live}

    for r in (config.router, insights.router, farms.router, alerts.router, rules.router, ops.router, field.router):
        app.include_router(r, prefix="/v1")

    # Web console (/) and field app (/field): static files, same origin as the API.
    web = Path(__file__).resolve().parent.parent / "web"

    @app.get("/media/{media_id}", include_in_schema=False)
    def media(request: Request, media_id: str, exp: int | None = None, sig: str | None = None):
        """Photo evidence, only through a signed link that an authorised API response handed out (media.py)."""
        from ..models import Media

        if not media_id.isalnum() or not media_links.verify(media_id, exp, sig):
            return _problem(403, "photo link is invalid or has expired; reopen the item to get a new one",
                            request=request)
        with session_scope() as session:
            m = session.get(Media, media_id)
            if m is None:
                return _problem(404, "not found", request=request)
            return FileResponse(m.path, media_type=m.content_type,
                                headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/field", include_in_schema=False)
    def field_app():
        return FileResponse(web / "field.html")

    app.mount("/", StaticFiles(directory=web, html=True), name="web")
    return app


app = create_app()
