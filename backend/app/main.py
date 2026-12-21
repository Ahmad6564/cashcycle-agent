"""FastAPI application factory.

Phase 0 exposes health only; the routers listed in blueprint 11 are added in
later phases.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.actions import router as actions_router
from app.api.bank import router as bank_router
from app.api.demo import router as demo_router
from app.api.events import router as events_router
from app.api.health import router as health_router
from app.api.invoices import router as invoices_router
from app.api.messages import router as messages_router
from app.api.reports import router as reports_router
from app.config import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level.upper())

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        description=(
            "Autonomous SME receivables agent for the UAE, built on Peppol PINT AE."
        ),
        docs_url="/docs",
        openapi_url="/openapi.json",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Health is served both at the root (for container healthchecks) and under
    # the API prefix (for the frontend).
    app.include_router(health_router)
    app.include_router(health_router, prefix=settings.api_prefix)

    # Domain routers (blueprint 11); more are added in later phases.
    app.include_router(invoices_router, prefix=settings.api_prefix)
    app.include_router(actions_router, prefix=settings.api_prefix)
    app.include_router(bank_router, prefix=settings.api_prefix)
    app.include_router(reports_router, prefix=settings.api_prefix)
    app.include_router(demo_router, prefix=settings.api_prefix)
    app.include_router(messages_router, prefix=settings.api_prefix)
    app.include_router(events_router, prefix=settings.api_prefix)

    return app


app = create_app()
