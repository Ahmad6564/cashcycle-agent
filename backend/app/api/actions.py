"""Actions API (blueprint 11) — the Approval inbox.

Lists proposed actions (chases, etc.) and lets a human approve or reject them.
Approving a ``send_chase`` executes it through the Approval Gate, which records
the outbound message and sends the email.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api._tenant import get_tenant_id
from app.db import get_session
from app.orchestrator.service import decide_action

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/actions", tags=["actions"])


class ActionOut(BaseModel):
    id: uuid.UUID
    type: str
    status: str
    risk_level: str
    requires_approval: bool
    invoice_id: uuid.UUID | None
    buyer_id: uuid.UUID | None
    rationale: str | None
    payload: dict[str, Any]
    error: str | None


class RejectBody(BaseModel):
    reason: str = "rejected"


def _out(action: Any) -> ActionOut:
    return ActionOut(
        id=action.id, type=action.type, status=action.status,
        risk_level=action.risk_level, requires_approval=action.requires_approval,
        invoice_id=action.invoice_id, buyer_id=action.buyer_id,
        rationale=action.rationale, payload=action.payload, error=action.error,
    )


@router.get("", response_model=list[ActionOut])
async def list_actions(
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
    status: str | None = Query(default=None),
    limit: int = Query(default=50, le=200),
) -> list[ActionOut]:
    from app.core.models import Action

    stmt = (
        select(Action)
        .where(Action.tenant_id == tenant_id)
        .order_by(Action.created_at.desc())
        .limit(limit)
    )
    if status:
        stmt = stmt.where(Action.status == status)
    rows = await session.execute(stmt)
    return [_out(a) for a in rows.scalars().all()]


async def _decide(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    action_id: uuid.UUID,
    *,
    approve: bool,
    reason: str,
):
    try:
        action = await decide_action(
            session, tenant_id, action_id, approve=approve, reason=reason
        )
    except Exception as exc:
        await session.rollback()
        logger.exception("action decision failed for %s", action_id)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if action is None:
        raise HTTPException(status_code=404, detail="Action not found.")
    await session.commit()
    await session.refresh(action)
    return _out(action)


@router.post("/{action_id}/approve", response_model=ActionOut)
async def approve_action(
    action_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> ActionOut:
    return await _decide(session, tenant_id, action_id, approve=True, reason="")


@router.post("/{action_id}/reject", response_model=ActionOut)
async def reject_action(
    action_id: uuid.UUID,
    body: RejectBody,
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> ActionOut:
    return await _decide(
        session, tenant_id, action_id, approve=False, reason=body.reason,
    )


__all__ = ["router"]
