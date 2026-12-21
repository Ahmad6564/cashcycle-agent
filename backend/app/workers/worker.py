"""arq worker entry point.

Registers the heartbeat plus the invoice-validation job (blueprint 13). Chase
timers, promise checks and overdue sweeps are added in later Phase 2 steps.
"""

from __future__ import annotations

import logging
from typing import Any, ClassVar

from arq.connections import RedisSettings
from arq.cron import cron

from app.config import get_settings
from app.workers.jobs import (
    generate_weekly_report,
    heartbeat,
    process_invoice_validation,
)

logger = logging.getLogger(__name__)


async def startup(ctx: dict[str, Any]) -> None:
    logger.info("cashcycle worker started")


async def shutdown(ctx: dict[str, Any]) -> None:
    logger.info("cashcycle worker stopped")


class WorkerSettings:
    """arq picks this class up via `arq app.workers.worker.WorkerSettings`."""

    functions: ClassVar[list] = [
        heartbeat, process_invoice_validation, generate_weekly_report,
    ]
    cron_jobs: ClassVar[list] = [cron(heartbeat, minute={0, 30}, run_at_startup=True)]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 10
    job_timeout = 300
