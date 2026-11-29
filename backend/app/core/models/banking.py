"""Bank statements, statement lines and invoice matches (blueprint 3.1).

`bank_statements` is not named in 3.1 but `bank_lines.statement_id` implies
it; it is added here so the ingestion adapter (8) has somewhere to record the
source file and column map of each upload.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Date, DateTime, ForeignKey, Index, Numeric, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import BankLineMatchStatus
from app.core.models.base import Base, TenantScopedMixin, TimestampMixin, UUIDPKMixin


class BankStatement(UUIDPKMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "bank_statements"

    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    # csv | pdf
    source_type: Mapped[str] = mapped_column(String(8), nullable=False)
    file_path: Mapped[str | None] = mapped_column(String(1024))
    period_start: Mapped[date | None] = mapped_column(Date)
    period_end: Mapped[date | None] = mapped_column(Date)
    # Column map used for CSV ingestion, or extraction metadata for PDF.
    ingest_meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    __table_args__ = (Index("ix_bank_statements_tenant_id", "tenant_id"),)


class BankLine(UUIDPKMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "bank_lines"

    statement_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("bank_statements.id", ondelete="CASCADE")
    )
    txn_date: Mapped[date] = mapped_column(Date, nullable=False)
    value_date: Mapped[date | None] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="AED")
    reference: Mapped[str | None] = mapped_column(String(512))
    counterparty_raw: Mapped[str | None] = mapped_column(String(512))
    # Verbatim source row, kept for audit and for re-parsing.
    raw: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    match_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=BankLineMatchStatus.UNMATCHED.value
    )

    __table_args__ = (
        Index("ix_bank_lines_tenant_id", "tenant_id"),
        Index("ix_bank_lines_statement_id", "statement_id"),
        Index("ix_bank_lines_tenant_id_match_status", "tenant_id", "match_status"),
        Index("ix_bank_lines_txn_date", "txn_date"),
    )


class Match(UUIDPKMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "matches"

    bank_line_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("bank_lines.id", ondelete="CASCADE"),
        nullable=False,
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="CASCADE"),
        nullable=False,
    )
    amount_applied: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    method: Mapped[str] = mapped_column(String(16), nullable=False)
    match_type: Mapped[str] = mapped_column(String(16), nullable=False)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_matches_tenant_id", "tenant_id"),
        Index("ix_matches_bank_line_id", "bank_line_id"),
        Index("ix_matches_invoice_id", "invoice_id"),
    )


__all__ = ["BankLine", "BankStatement", "Match"]
