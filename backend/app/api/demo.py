"""Demo controls (blueprint 11).

A virtual clock so the chase lifecycle can be demonstrated in seconds instead of
days: advancing the clock moves the tenant's time forward and immediately runs
the chase sweep, so due chases appear in the Approvals inbox.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api._tenant import get_tenant_id
from app.core import clock
from app.db import get_session
from app.orchestrator.service import (
    run_chase_sweep,
    run_escalation_sweep,
)

router = APIRouter(prefix="/demo", tags=["demo"])


class AdvanceClockBody(BaseModel):
    days: int = Field(default=7, ge=0, le=400)


class ClockState(BaseModel):
    today: str
    offset_days: int
    chases_fired: int
    escalations_fired: int = 0


@router.post("/advance-clock", response_model=ClockState)
async def advance_clock(
    body: AdvanceClockBody,
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> ClockState:
    clock.advance(tenant_id, days=body.days)
    chases = await run_chase_sweep(session, tenant_id)
    escalations = await run_escalation_sweep(session, tenant_id)
    await session.commit()
    return ClockState(
        today=clock.today(tenant_id).isoformat(),
        offset_days=clock.get_offset(tenant_id).days,
        chases_fired=chases,
        escalations_fired=escalations,
    )


@router.post("/reset-clock", response_model=ClockState)
async def reset_clock(
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> ClockState:
    clock.reset(tenant_id)
    return ClockState(
        today=clock.today(tenant_id).isoformat(), offset_days=0, chases_fired=0
    )


@router.post("/chase-sweep", response_model=ClockState)
async def chase_sweep(
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> ClockState:
    fired = await run_chase_sweep(session, tenant_id)
    await session.commit()
    return ClockState(
        today=clock.today(tenant_id).isoformat(),
        offset_days=clock.get_offset(tenant_id).days,
        chases_fired=fired,
    )


@router.post("/escalation-sweep", response_model=ClockState)
async def escalation_sweep(
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> ClockState:
    fired = await run_escalation_sweep(session, tenant_id)
    await session.commit()
    return ClockState(
        today=clock.today(tenant_id).isoformat(),
        offset_days=clock.get_offset(tenant_id).days,
        chases_fired=0,
        escalations_fired=fired,
    )


__all__ = ["router"]
