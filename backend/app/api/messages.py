"""Messages API (blueprint 11, §5.3/5.4) — inbound buyer communication.

* ``POST /api/messages/inbound`` — a buyer replies (email, WhatsApp, portal).
  The message is PII-masked, recorded on the invoice thread, and the
  ``message.inbound`` event is published so the state machine can act:
  an intent of ``promise`` moves the invoice to PROMISED and schedules a
  promise check; ``dispute`` moves it to DISPUTED and kicks off a dispute
  re-validation.
* ``GET  /api/messages`` — list messages for an invoice, both directions.

PII masking runs on every write (blueprint 7): the raw body is stored for the
operator's audit trail, the masked body is what LLM-powered features see.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api._tenant import get_tenant_id
from app.core.enums import MessageChannel, MessageDirection, MessageIntent
from app.core.events import EventType
from app.core.pii import PiiMasker
from app.db import get_session
from app.orchestrator.service import process_event

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/messages", tags=["messages"])

_ALLOWED_INTENTS = {m.value for m in MessageIntent}
_ALLOWED_CHANNELS = {c.value for c in MessageChannel}


class InboundMessageIn(BaseModel):
    invoice_id: uuid.UUID
    channel: str = Field(default=MessageChannel.EMAIL.value)
    subject: str | None = Field(default=None, max_length=512)
    body: str = Field(min_length=1)
    intent: str = Field(default=MessageIntent.UNKNOWN.value)
    intent_confidence: float | None = Field(default=None, ge=0, le=1)
    extracted: dict[str, Any] | None = None
    thread_id: str | None = Field(default=None, max_length=255)


class MessageOut(BaseModel):
    id: uuid.UUID
    invoice_id: uuid.UUID | None
    buyer_id: uuid.UUID | None
    direction: str
    channel: str
    subject: str | None
    body_masked: str | None
    intent: str
    sent_at: str | None
    thread_id: str | None


def _out(m: Any) -> MessageOut:
    return MessageOut(
        id=m.id, invoice_id=m.invoice_id, buyer_id=m.buyer_id,
        direction=m.direction, channel=m.channel, subject=m.subject,
        body_masked=m.body_masked, intent=m.intent,
        sent_at=m.sent_at.isoformat() if m.sent_at else None,
        thread_id=m.thread_id,
    )


@router.post("/inbound", response_model=MessageOut, status_code=201)
async def record_inbound(
    body: InboundMessageIn,
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> MessageOut:
    """Record a buyer reply and fan it out to the state machine."""
    from app.core.models import Invoice, Message

    if body.channel not in _ALLOWED_CHANNELS:
        raise HTTPException(
            status_code=400,
            detail=f"channel must be one of {sorted(_ALLOWED_CHANNELS)}",
        )
    if body.intent not in _ALLOWED_INTENTS:
        raise HTTPException(
            status_code=400,
            detail=f"intent must be one of {sorted(_ALLOWED_INTENTS)}",
        )

    inv = await session.get(Invoice, body.invoice_id)
    if inv is None or inv.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Invoice not found.")

    masker = PiiMasker()
    masked = masker.mask(body.body)
    message = Message(
        tenant_id=tenant_id, invoice_id=inv.id, buyer_id=inv.buyer_id,
        direction=MessageDirection.INBOUND.value, channel=body.channel,
        subject=body.subject, body=body.body, body_masked=masked.text,
        intent=body.intent,
        intent_confidence=body.intent_confidence,
        extracted=body.extracted,
        sent_at=datetime.now(UTC),
        thread_id=body.thread_id,
    )
    session.add(message)
    await session.flush()

    try:
        await process_event(
            session, tenant_id, EventType.MESSAGE_INBOUND,
            {
                "invoice_id": str(inv.id), "message_id": str(message.id),
                "intent": body.intent,
                "extracted": body.extracted or {},
            },
        )
        await session.commit()
    except Exception as exc:
        await session.rollback()
        logger.exception("inbound message processing failed")
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    await session.refresh(message)
    return _out(message)


@router.get("", response_model=list[MessageOut])
async def list_messages(
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
    invoice_id: uuid.UUID | None = Query(default=None),
    direction: str | None = Query(default=None),
    limit: int = Query(default=100, le=500),
) -> list[MessageOut]:
    from app.core.models import Message

    stmt = (
        select(Message)
        .where(Message.tenant_id == tenant_id)
        .order_by(Message.sent_at.desc().nullslast(), Message.created_at.desc())
        .limit(limit)
    )
    if invoice_id is not None:
        stmt = stmt.where(Message.invoice_id == invoice_id)
    if direction is not None:
        stmt = stmt.where(Message.direction == direction)
    rows = await session.execute(stmt)
    return [_out(m) for m in rows.scalars().all()]


__all__ = ["router"]
