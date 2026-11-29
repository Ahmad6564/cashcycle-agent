"""Messages and payment promises (blueprint 3.1)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Date, DateTime, ForeignKey, Index, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import MessageIntent, PromiseStatus
from app.core.models.base import Base, TenantScopedMixin, TimestampMixin, UUIDPKMixin


class Message(UUIDPKMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "messages"

    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("invoices.id", ondelete="SET NULL")
    )
    buyer_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("buyers.id", ondelete="SET NULL")
    )
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    language: Mapped[str | None] = mapped_column(String(2))
    subject: Mapped[str | None] = mapped_column(String(512))
    # Human-facing body; may contain PII and is never sent to an LLM.
    body: Mapped[str | None] = mapped_column(Text)
    # PII-masked body: safe for LLM input and for audit storage (blueprint 7).
    body_masked: Mapped[str | None] = mapped_column(Text)
    intent: Mapped[str] = mapped_column(
        String(16), nullable=False, default=MessageIntent.UNKNOWN.value
    )
    intent_confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    # Promise date/amount, dispute reason, paid-claim reference, etc.
    extracted: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    action_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("actions.id", ondelete="SET NULL")
    )
    thread_id: Mapped[str | None] = mapped_column(String(255))

    __table_args__ = (
        Index("ix_messages_tenant_id", "tenant_id"),
        Index("ix_messages_invoice_id", "invoice_id"),
        Index("ix_messages_buyer_id_sent_at", "buyer_id", "sent_at"),
        Index("ix_messages_thread_id", "thread_id"),
    )


class Promise(UUIDPKMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "promises"

    invoice_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
    )
    buyer_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("buyers.id", ondelete="CASCADE"),
        nullable=False,
    )
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    promised_date: Mapped[date] = mapped_column(Date, nullable=False)
    source_message_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("messages.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=PromiseStatus.OPEN.value
    )

    __table_args__ = (
        Index("ix_promises_tenant_id", "tenant_id"),
        Index("ix_promises_invoice_id", "invoice_id"),
        Index("ix_promises_buyer_id_status", "buyer_id", "status"),
    )


__all__ = ["Message", "Promise"]
