"""arq worker entry point.

Phase 0 registers only a heartbeat job so `docker compose up` brings up a
worker that provably connects to Redis. Chase timers, promise checks and
overdue sweeps are registered here from Phase 2 onwards (blueprint 13).
"""

from __future__ import annotations

import logging
from typing import Any, ClassVar

from arq.connections import RedisSettings
from arq.cron import cron

from app.config import get_settings

logger = logging.getLogger(__name__)


async def heartbeat(ctx: dict[str, Any]) -> str:
    """Prove the worker loop is alive; replaced by real sweeps in Phase 2."""
    logger.info("worker heartbeat")
    return "ok"


async def startup(ctx: dict[str, Any]) -> None:
    logger.info("cashcycle worker started")


async def shutdown(ctx: dict[str, Any]) -> None:
    logger.info("cashcycle worker stopped")


class WorkerSettings:
    """arq picks this class up via `arq app.workers.worker.WorkerSettings`."""

    functions: ClassVar[list] = [heartbeat]
    cron_jobs: ClassVar[list] = [cron(heartbeat, minute={0, 30}, run_at_startup=True)]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 10
    job_timeout = 300
