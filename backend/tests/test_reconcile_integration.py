"""End-to-end reconciliation against a REAL Postgres (blueprint 5.5/6).

Ingest a statement, reconcile, and assert the full trail: invoice state
(PAID / PARTIALLY_PAID), the ``matches`` row, the bank line's status, the
events and the audit transitions. Skipped when no Postgres is reachable; rolls
back so nothing persists.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings
from app.core.enums import BankLineMatchStatus, InvoiceState
from app.core.policy_defaults import DEFAULT_TENANT_POLICY
from app.db import _async_url
from app.orchestrator.service import (
    decide_action,
    ingest_statement,
    reconcile_tenant,
)
from app.seed.generate import SUPPLIER

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    engine = create_async_engine(_async_url(get_settings().database_url))
    try:
        from app.core.models import Base

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    except Exception as exc:  # pragma: no cover - environment-dependent
        await engine.dispose()
        pytest.skip(f"Postgres not reachable: {exc}")

    maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with maker() as s:
        try:
            yield s
        finally:
            await s.rollback()
    await engine.dispose()


async def _open_invoice(session: AsyncSession, *, total: str, number: str):
    """A tenant + approver + buyer + one SENT (open) invoice. Returns ids."""
    from app.core.models import Buyer, Invoice, Tenant, User

    tenant = Tenant(
        name=f"Recon {uuid.uuid4()}", trn=SUPPLIER["trn"], tin=SUPPLIER["tin"],
        policy=dict(DEFAULT_TENANT_POLICY),
    )
    session.add(tenant)
    await session.flush()
    session.add(
        User(
            tenant_id=tenant.id, email=f"ap-{uuid.uuid4()}@x.example", name="Approver",
            role="approver", password_hash="x",
        )
    )
    buyer = Buyer(
        tenant_id=tenant.id, name="Marina Towers FM", trn="100222333444555",
        tin="1112223334", payment_terms_days=30,
    )
    session.add(buyer)
    await session.flush()
    invoice = Invoice(
        tenant_id=tenant.id, buyer_id=buyer.id, number=number,
        issue_date=date(2026, 1, 1), due_date=date(2026, 1, 31),
        expected_payment_date=date(2026, 2, 3), currency="AED",
        subtotal=Decimal(total), vat_amount=Decimal("0"), total=Decimal(total),
        state=InvoiceState.SENT.value, lines=[],
    )
    session.add(invoice)
    await session.flush()
    return tenant.id, invoice.id


async def test_full_payment_auto_applies_and_marks_paid(session: AsyncSession) -> None:
    from app.core.events import EventType
    from app.core.models import AuditEvent, BankLine, Invoice, Match

    tenant_id, invoice_id = await _open_invoice(
        session, total="5250.00", number="INV-REC-1"
    )
    _, count = await ingest_statement(
        session, tenant_id, filename="feb.csv", source_type="csv",
        lines=[{
            "txn_date": date(2026, 2, 4), "amount": Decimal("5250.00"),
            "reference": "Payment INV-REC-1", "counterparty": "Marina Towers FM",
            "currency": "AED", "raw": {},
        }],
    )
    assert count == 1

    summary = await reconcile_tenant(session, tenant_id)
    assert summary["matched"] == 1

    inv = await session.get(Invoice, invoice_id)
    assert inv.state == InvoiceState.PAID.value
    assert inv.paid_amount == Decimal("5250.00")

    matches = (
        await session.execute(select(Match).where(Match.invoice_id == invoice_id))
    ).scalars().all()
    assert len(matches) == 1 and matches[0].match_type == "full"

    line = (await session.execute(select(BankLine))).scalars().first()
    assert line.match_status == BankLineMatchStatus.MATCHED.value

    events = {
        row[0]
        for row in (
            await session.execute(
                select(AuditEvent.details["to"].astext).where(
                    AuditEvent.tenant_id == tenant_id,
                    AuditEvent.kind == "state_transition",
                )
            )
        ).all()
    }
    assert InvoiceState.PAID.value in events
    # the match event was published
    from app.core.models import Event

    evt = await session.execute(
        select(func.count()).select_from(Event).where(
            Event.tenant_id == tenant_id, Event.type == EventType.BANK_MATCH_APPLIED
        )
    )
    assert evt.scalar() >= 1


async def test_partial_payment_needs_approval_then_marks_partially_paid(
    session: AsyncSession,
) -> None:
    from app.core.models import Action, Invoice

    tenant_id, invoice_id = await _open_invoice(
        session, total="10000.00", number="INV-REC-2"
    )
    await ingest_statement(
        session, tenant_id, filename="feb.csv", source_type="csv",
        lines=[{
            "txn_date": date(2026, 2, 4), "amount": Decimal("4000.00"),
            "reference": "INV-REC-2 part payment", "counterparty": "Marina Towers FM",
            "currency": "AED", "raw": {},
        }],
    )
    summary = await reconcile_tenant(session, tenant_id)
    assert summary["review"] == 1  # partial is not auto-applied

    inv = await session.get(Invoice, invoice_id)
    assert inv.state == InvoiceState.SENT.value  # not applied yet
    action = (
        await session.execute(
            select(Action).where(
                Action.tenant_id == tenant_id, Action.type == "apply_match"
            )
        )
    ).scalars().one()
    assert action.status == "proposed"

    # Approve → payment applies, invoice becomes partially paid.
    await decide_action(session, tenant_id, action.id, approve=True)
    inv = await session.get(Invoice, invoice_id)
    assert inv.state == InvoiceState.PARTIALLY_PAID.value
    assert inv.paid_amount == Decimal("4000.00")


async def test_unrelated_payment_is_unmatched(session: AsyncSession) -> None:
    from app.core.models import BankLine

    tenant_id, _ = await _open_invoice(session, total="5250.00", number="INV-REC-3")
    await ingest_statement(
        session, tenant_id, filename="feb.csv", source_type="csv",
        lines=[{
            "txn_date": date(2026, 2, 4), "amount": Decimal("333.33"),
            "reference": "unknown", "counterparty": "Someone Else",
            "currency": "AED", "raw": {},
        }],
    )
    summary = await reconcile_tenant(session, tenant_id)
    assert summary["unmatched"] == 1

    line = (await session.execute(select(BankLine))).scalars().one()
    assert line.match_status == BankLineMatchStatus.UNMATCHED.value
