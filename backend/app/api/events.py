"""Events API (blueprint 11, §4) — the activity feed.

* ``GET /api/events`` — paginated event log, newest first, optionally filtered
  by ``type`` or ``invoice_id``. The UI's timeline uses it to show what the
  system did and when; operators use it to debug cascades.

The events table is the orchestrator's append-only activity log, so this
endpoint reads through the same source of truth the state machine does rather
than reconstructing anything.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api._tenant import get_tenant_id
from app.db import get_session

router = APIRouter(prefix="/events", tags=["events"])


class EventOut(BaseModel):
    id: uuid.UUID
    type: str
    payload: dict[str, Any]
    status: str
    occurred_at: str
    idempotency_key: str | None


@router.get("", response_model=list[EventOut])
async def list_events(
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
    type: str | None = Query(default=None, description="Filter by event type."),
    invoice_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[EventOut]:
    from app.core.models import Event

    stmt = (
        select(Event)
        .where(Event.tenant_id == tenant_id)
        .order_by(Event.occurred_at.desc())
        .limit(limit)
    )
    if type:
        stmt = stmt.where(Event.type == type)
    if invoice_id is not None:
        stmt = stmt.where(Event.payload["invoice_id"].astext == str(invoice_id))
    rows = await session.execute(stmt)
    return [
        EventOut(
            id=e.id, type=e.type, payload=e.payload, status=e.status,
            occurred_at=e.occurred_at.isoformat(),
            idempotency_key=e.idempotency_key,
        )
        for e in rows.scalars().all()
    ]


__all__ = ["router"]
