"""Approval gate actions, the event log, the audit log and KPI snapshots.

(Blueprint 3.1, 6 and 15.) The audit log is append-only by design: no update
or delete path exists in the API.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import ActionStatus, EventStatus, RiskLevel
from app.core.models.base import Base, TenantScopedMixin, TimestampMixin, UUIDPKMixin


class Action(UUIDPKMixin, TimestampMixin, TenantScopedMixin, Base):
    """A proposed side-effect. Nothing leaves the system except through here."""

    __tablename__ = "actions"

    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("invoices.id", ondelete="CASCADE")
    )
    buyer_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("buyers.id", ondelete="CASCADE")
    )
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    # Fully rendered message or document, plus metadata.
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    # The agent's reasoning, PII-masked.
    rationale: Mapped[str | None] = mapped_column(Text)
    risk_level: Mapped[str] = mapped_column(
        String(8), nullable=False, default=RiskLevel.HIGH.value
    )
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ActionStatus.PROPOSED.value
    )
    # "agent:<name>" or "user:<id>".
    proposed_by: Mapped[str] = mapped_column(String(64), nullable=False)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index("ix_actions_tenant_id", "tenant_id"),
        Index("ix_actions_tenant_id_status", "tenant_id", "status"),
        Index("ix_actions_invoice_id", "invoice_id"),
        Index("ix_actions_buyer_id", "buyer_id"),
    )


class Event(UUIDPKMixin, TimestampMixin, TenantScopedMixin, Base):
    """Domain event. Handlers must be idempotent (hard rule 7)."""

    __tablename__ = "events"

    type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handler: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=EventStatus.PENDING.value
    )
    # Caller-supplied key used to make re-delivery a no-op.
    idempotency_key: Mapped[str | None] = mapped_column(String(255))

    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_events_tenant_id_idempotency_key",
        ),
        Index("ix_events_tenant_id", "tenant_id"),
        Index("ix_events_tenant_id_status", "tenant_id", "status"),
        Index("ix_events_type_occurred_at", "type", "occurred_at"),
    )


class AuditEvent(UUIDPKMixin, TenantScopedMixin, Base):
    """Append-only audit record. Every LLM call and state change lands here."""

    __tablename__ = "audit_events"

    # "agent:<name>" | "user:<id>" | "system"
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    ref_type: Mapped[str | None] = mapped_column(String(32))
    ref_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True))
    # For llm_call: model, prompt_hash, input_masked, output, tokens, cost, latency.
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("ix_audit_events_tenant_id", "tenant_id"),
        Index("ix_audit_events_ref_type_ref_id", "ref_type", "ref_id"),
        Index("ix_audit_events_tenant_id_kind", "tenant_id", "kind"),
        Index("ix_audit_events_created_at", "created_at"),
    )


class KpiSnapshot(UUIDPKMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "kpi_snapshots"

    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    # "baseline" (pre-agent seed period) or "current".
    series: Mapped[str] = mapped_column(String(16), nullable=False, default="current")

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "as_of", "series", name="uq_kpi_snapshots_tenant_id_as_of_series"
        ),
        Index("ix_kpi_snapshots_tenant_id", "tenant_id"),
    )


__all__ = ["Action", "AuditEvent", "Event", "KpiSnapshot"]
