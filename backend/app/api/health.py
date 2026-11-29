"""Health and readiness endpoints.

`/health` is dependency-free so a container healthcheck never fails because
Postgres is slow to start. `/health/ready` actually touches Postgres and Redis
and is the one to poll before running the demo.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from app import __version__
from app.config import get_settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    service: str
    version: str
    env: str


class ReadinessResponse(BaseModel):
    status: Literal["ready", "degraded"]
    checks: dict[str, Any]


@router.get("/health", response_model=HealthResponse, summary="Liveness probe")
async def health() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(
        service=settings.app_name, version=__version__, env=settings.app_env
    )


@router.get("/health/ready", response_model=ReadinessResponse, summary="Readiness probe")
async def readiness() -> ReadinessResponse:
    checks: dict[str, Any] = {}

    try:
        from app.db import engine

        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["postgres"] = {"ok": True}
    except Exception as exc:
        checks["postgres"] = {"ok": False, "error": type(exc).__name__}

    try:
        from redis.asyncio import Redis

        client = Redis.from_url(get_settings().redis_url)
        try:
            await client.ping()
            checks["redis"] = {"ok": True}
        finally:
            await client.aclose()
    except Exception as exc:
        checks["redis"] = {"ok": False, "error": type(exc).__name__}

    ok = all(c.get("ok") for c in checks.values())
    return ReadinessResponse(status="ready" if ok else "degraded", checks=checks)
