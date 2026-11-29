"""Invoices and their supporting documents (blueprint 3.1)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import AspStatus, DocSource, InvoiceState
from app.core.models.base import Base, TenantScopedMixin, TimestampMixin, UUIDPKMixin

MONEY = Numeric(18, 2)


class Invoice(UUIDPKMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "invoices"

    buyer_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("buyers.id", ondelete="RESTRICT"),
        nullable=False,
    )
    number: Mapped[str] = mapped_column(String(64), nullable=False)
    issue_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="AED")

    subtotal: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)
    vat_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)
    total: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)
    retention_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)

    # --- Lifecycle: owned by core/state_machine.py, never by an agent -----
    state: Mapped[str] = mapped_column(
        String(32), nullable=False, default=InvoiceState.DRAFT.value
    )
    state_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # --- E-invoicing ------------------------------------------------------
    pint_ae_xml: Mapped[str | None] = mapped_column(Text)
    pint_ae_version: Mapped[str | None] = mapped_column(String(32))
    validation_result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    asp_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=AspStatus.NOT_SENT.value
    )
    asp_response: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    # --- Commercial references -------------------------------------------
    po_number: Mapped[str | None] = mapped_column(String(64))
    dn_number: Mapped[str | None] = mapped_column(String(64))

    # --- Collections ------------------------------------------------------
    expected_payment_date: Mapped[date | None] = mapped_column(Date)
    promised_date: Mapped[date | None] = mapped_column(Date)
    paid_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)
    short_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)
    escalation_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # Line shape: description, qty, unit_price, vat_rate, line_total.
    lines: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_invoices_tenant_id_number"),
        Index("ix_invoices_tenant_id", "tenant_id"),
        Index("ix_invoices_tenant_id_state", "tenant_id", "state"),
        Index("ix_invoices_buyer_id", "buyer_id"),
        Index("ix_invoices_due_date", "due_date"),
        Index("ix_invoices_expected_payment_date", "expected_payment_date"),
    )


class SupportingDoc(UUIDPKMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "supporting_docs"

    invoice_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
    )
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    number: Mapped[str | None] = mapped_column(String(64))
    # Parsed document lines, same shape as invoices.lines where applicable.
    data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    file_path: Mapped[str | None] = mapped_column(String(1024))
    source: Mapped[str] = mapped_column(
        String(16), nullable=False, default=DocSource.SEED.value
    )

    __table_args__ = (
        Index("ix_supporting_docs_tenant_id", "tenant_id"),
        Index("ix_supporting_docs_invoice_id_type", "invoice_id", "type"),
    )


__all__ = ["Invoice", "SupportingDoc"]
