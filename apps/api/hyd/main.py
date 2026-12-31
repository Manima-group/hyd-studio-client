"""ASGI application: routers under /api/v1, security headers, CORS with explicit origins, health checks."""

from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from hyd.config import Settings, get_settings
from hyd.core import errors
from hyd.core.errors import NotFound
from hyd.core.limits import ConcurrencyLimit
from hyd.core.observe import Observe, setup_logging
from hyd.db import get_db
from hyd.models import MediaAsset, Organization
from hyd.routers import (
    admin,
    attendance,
    auth,
    client_access,
    crm,
    documents,
    estimates,
    finance,
    media,
    overview,
    portal,
    procurement,
    projects,
    quality,
    quotes,
    reports,
    review,
    surveys,
    visits,
)
from hyd.routers import errors as error_list
from hyd.services.storage import get_storage

API_PREFIX = "/api/v1"

public = APIRouter(prefix="/public", tags=["public"])


@public.get("/branding")
def branding(db: Session = Depends(get_db)):
    """Organization branding only. Never project, client or financial data (safe before client verification)."""
    org = db.scalar(select(Organization))
    return {"display_name": org.display_name if org else None, "has_logo": bool(org and org.logo_media_id),
            "configured": org is not None}


@public.get("/logo")
def logo(db: Session = Depends(get_db)):
    org = db.scalar(select(Organization))
    if org is None or org.logo_media_id is None:
        raise NotFound("Logo")
    m = db.get(MediaAsset, org.logo_media_id)
    return Response(get_storage().get(m.storage_key), media_type=m.mime,
                    headers={"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"})


def _security_headers(settings: Settings) -> dict[str, str]:
    h = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Permissions-Policy": "camera=(self), geolocation=(self), microphone=()",
        "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
        "X-Robots-Tag": "noindex, nofollow",
    }
    if settings.cookie_secure:
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return h


def create_app() -> FastAPI:
    settings = get_settings()
    settings.require_secret()
    setup_logging()
    docs = settings.environment != "production"
    app = FastAPI(title="HYD Studio API", version="1.0.0", docs_url=f"{API_PREFIX}/docs" if docs else None,
                  openapi_url=f"{API_PREFIX}/openapi.json" if docs else None, redoc_url=None)
    errors.install(app)
    app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["content-type", "x-csrf-token", "idempotency-key", "x-correlation-id",
                                      "accept-language"])

    for r in (auth.router, auth.me_router, admin.router, crm.router, visits.router, projects.router, surveys.router,
              estimates.router, quotes.router, documents.router, finance.router, procurement.router, attendance.router,
              media.router,
              client_access.router, portal.router, quality.router, reports.router, overview.router, review.router,
              error_list.router, public):
        app.include_router(r, prefix=API_PREFIX)

    @app.get("/health", include_in_schema=False)
    def health():
        return {"status": "ok"}

    @app.get("/ready", include_in_schema=False)
    def ready(db: Session = Depends(get_db)):
        try:
            db.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001 - readiness must report, not raise
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ready"}

    # Outside everything that works: a request waits here before it can take a thread or a connection.
    app.add_middleware(ConcurrencyLimit, limit=settings.db_pool_size + settings.db_max_overflow)
    # Added last, so it is outermost and also sees the time a request spent waiting.
    app.add_middleware(Observe, headers=_security_headers(settings), on_error=errors.internal_error,
                       slow_ms=settings.slow_request_ms)

    return app


