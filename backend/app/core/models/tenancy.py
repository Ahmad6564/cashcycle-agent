"""Tenants and users (blueprint §3.1)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import Language, UserRole
from app.core.models.base import Base, TenantScopedMixin, TimestampMixin, UUIDPKMixin
from app.core.policy_defaults import DEFAULT_TENANT_POLICY


class Tenant(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "tenants"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    #: VAT TRN, 15 digits.
    trn: Mapped[str | None] = mapped_column(String(15))
    #: Corporate-tax registration number; first 10 digits used in the e-invoice.
    tin: Mapped[str | None] = mapped_column(String(32))
    policy: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=lambda: dict(DEFAULT_TENANT_POLICY)
    )
    locale_default: Mapped[str] = mapped_column(
        String(2), nullable=False, default=Language.EN.value
    )

    __table_args__ = (Index("ix_tenants_name", "name"),)


class User(UUIDPKMixin, TimestampMixin, TenantScopedMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(
        String(32), nullable=False, default=UserRole.FINANCE_USER.value
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "email", name="uq_users_tenant_id_email"),
        Index("ix_users_tenant_id", "tenant_id"),
    )


__all__ = ["Tenant", "User"]
