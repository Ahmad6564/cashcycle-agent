"""Reports API (blueprint 11) — AR analytics for the dashboard.

All figures come from the deterministic Reporter metrics; the summary endpoint
also includes the narrative. The sliced endpoints skip the narrative (no LLM
call) for speed.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api._tenant import get_tenant_id
from app.db import get_session
from app.orchestrator.service import build_report

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/reports", tags=["reports"])


async def _report(
    session: AsyncSession, tenant_id: uuid.UUID, *,
    with_narrative: bool, persist: bool = False,
) -> dict[str, Any]:
    try:
        report = await build_report(
            session, tenant_id, with_narrative=with_narrative, persist=persist
        )
        if persist:
            await session.commit()
    except Exception as exc:
        await session.rollback()
        logger.exception("report build failed")
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return report


@router.get("/summary")
async def summary(
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
    persist: bool = Query(default=False),
) -> dict[str, Any]:
    """Full report with narrative; ?persist=true also saves a KPI snapshot."""
    return await _report(session, tenant_id, with_narrative=True, persist=persist)


@router.get("/kpis")
async def kpis(
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> dict[str, Any]:
    return (await _report(session, tenant_id, with_narrative=False))["kpis"]


@router.get("/aging")
async def aging(
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> dict[str, Any]:
    return (await _report(session, tenant_id, with_narrative=False))["aging"]


@router.get("/forecast")
async def forecast(
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> list[dict[str, Any]]:
    return (await _report(session, tenant_id, with_narrative=False))["forecast_13w"]


@router.get("/buyers")
async def buyers(
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> list[dict[str, Any]]:
    return (await _report(session, tenant_id, with_narrative=False))["buyers"]


__all__ = ["router"]
