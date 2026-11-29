"""Buyers and their learned AP profiles (blueprint §3.1)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import Index, Numeric, SmallInteger, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.models.base import Base, TenantScopedMixin, TimestampMixin, UUIDPKMixin

#: Shape of `buyers.ap_profile`, learned by the AP-Navigator agent (§5.3).
EMPTY_AP_PROFILE: dict[str, Any] = {
    "approvers": [],
    "portal": None,
    "payment_run": None,
    "avg_days_to_pay": None,
    "dispute_rate": None,
    "promise_kept_rate": None,
    "last_updated_by": None,
    "evidence": [],
}


class Buyer(UUIDPKMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "buyers"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    trn: Mapped[str | None] = mapped_column(String(15))
    tin: Mapped[str | None] = mapped_column(String(32))
    contact_email: Mapped[str | None] = mapped_column(String(320))
    contact_phone: Mapped[str | None] = mapped_column(String(32))
    preferred_language: Mapped[str | None] = mapped_column(String(2))
    #: Contractual payment terms in days.
    payment_terms_days: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=30
    )
    ap_profile: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=lambda: dict(EMPTY_AP_PROFILE)
    )
    #: 0-100, computed by the AP-Navigator.
    reliability_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))

    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_buyers_tenant_id_name"),
        Index("ix_buyers_tenant_id", "tenant_id"),
        Index("ix_buyers_tenant_id_trn", "tenant_id", "trn"),
    )


__all__ = ["EMPTY_AP_PROFILE", "Buyer"]
