"""arq job definitions (blueprint 13).

The worker runs the *same* orchestrator the API uses, just in its own session —
so validation can be driven asynchronously (batch, scheduled, or enqueued)
without duplicating any lifecycle logic. The API still validates inline for an
immediate response; this is the async path the later phases' timers build on.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

logger = logging.getLogger(__name__)


async def heartbeat(ctx: dict[str, Any]) -> str:
    """Prove the worker loop is alive."""
    logger.info("worker heartbeat")
    return "ok"


async def process_invoice_validation(
    ctx: dict[str, Any], tenant_id: str, invoice_id: str
) -> str:
    """Run the validation cascade for one invoice in a fresh committed session."""
    from app.db import SessionLocal
    from app.orchestrator.service import validate_invoice

    async with SessionLocal() as session:
        try:
            await validate_invoice(
                session, uuid.UUID(tenant_id), uuid.UUID(invoice_id)
            )
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("validation job failed for invoice %s", invoice_id)
            raise
    logger.info("validated invoice %s", invoice_id)
    return "ok"


async def generate_weekly_report(ctx: dict[str, Any], tenant_id: str) -> str:
    """Build and persist the weekly AR report + KPI snapshot for a tenant."""
    from app.db import SessionLocal
    from app.orchestrator.service import build_report

    async with SessionLocal() as session:
        try:
            await build_report(
                session, uuid.UUID(tenant_id), persist=True, with_narrative=True
            )
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("weekly report failed for tenant %s", tenant_id)
            raise
    logger.info("weekly report generated for tenant %s", tenant_id)
    return "ok"


__all__ = ["generate_weekly_report", "heartbeat", "process_invoice_validation"]
