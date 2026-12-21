"""End-to-end escalation against a REAL Postgres (blueprint 5.6/6).

Seed an overdue invoice, run the escalation sweep, and assert: the invoice is
ESCALATED at the right level, a high-risk escalation action is proposed with the
decision brief, approving it records the draft, and the state transition is
audited. High-risk buyers get the claim-pack option. Skipped without Postgres;
rolls back.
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
from app.core.enums import ActionStatus, InvoiceState
from app.core.policy_defaults import DEFAULT_TENANT_POLICY
from app.db import _async_url
from app.orchestrator.service import decide_action, run_escalation_sweep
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


async def _overdue_invoice(session: AsyncSession, *, reliability: str | None):
    from app.core.models import Buyer, Invoice, Tenant, User

    tenant = Tenant(
        name=f"Esc {uuid.uuid4()}", trn=SUPPLIER["trn"], tin=SUPPLIER["tin"],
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
        tenant_id=tenant.id, name="Marina Towers", trn="100222333444555",
        tin="1112223334", contact_email="ap@buyer.example", payment_terms_days=30,
        reliability_score=Decimal(reliability) if reliability else None,
    )
    session.add(buyer)
    await session.flush()
    invoice = Invoice(
        tenant_id=tenant.id, buyer_id=buyer.id, number=f"ESC-{uuid.uuid4().hex[:8]}",
        issue_date=date(2026, 1, 1), due_date=date(2026, 1, 31), currency="AED",
        subtotal=Decimal("20000.00"), vat_amount=Decimal("0"), total=Decimal("20000.00"),
        state=InvoiceState.SENT.value, lines=[],
    )
    session.add(invoice)
    await session.flush()
    return tenant.id, invoice.id


async def test_overdue_invoice_escalates_and_proposes_action(
    session: AsyncSession,
) -> None:
    from app.core.models import Action, AuditEvent, Invoice

    tenant_id, invoice_id = await _overdue_invoice(session, reliability="80")
    fired = await run_escalation_sweep(session, tenant_id)
    assert fired == 1

    inv = await session.get(Invoice, invoice_id)
    assert inv.state == InvoiceState.ESCALATED.value
    assert inv.escalation_level == 3  # ~320 days overdue

    action = (
        await session.execute(select(Action).where(Action.tenant_id == tenant_id))
    ).scalars().one()
    assert action.status == ActionStatus.PROPOSED.value
    assert action.risk_level == "high"
    assert action.payload["brief"]["level"] == 3
    assert action.payload["brief"]["amount_outstanding"] == "20000.00"

    transitions = {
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
    assert InvoiceState.ESCALATED.value in transitions


async def test_high_risk_buyer_gets_claim_pack_and_records_on_approval(
    session: AsyncSession,
) -> None:
    from app.core.enums import MessageDirection
    from app.core.models import Action, Message

    tenant_id, invoice_id = await _overdue_invoice(session, reliability="20")
    await run_escalation_sweep(session, tenant_id)

    action = (
        await session.execute(select(Action).where(Action.tenant_id == tenant_id))
    ).scalars().one()
    assert action.type == "file_claim_draft"
    assert "DRAFT" in action.payload["option"]["documents"]["cover_letter"]

    # Approve → a draft record is written (nothing is filed externally).
    await decide_action(session, tenant_id, action.id, approve=True)
    refreshed = await session.get(Action, action.id)
    assert refreshed.status == ActionStatus.EXECUTED.value

    msg_count = await session.execute(
        select(func.count()).select_from(Message).where(
            Message.invoice_id == invoice_id,
            Message.direction == MessageDirection.INTERNAL.value,
        )
    )
    assert msg_count.scalar() == 1


async def test_not_yet_overdue_enough_is_not_escalated(session: AsyncSession) -> None:
    from app.core.models import Invoice

    tenant_id, invoice_id = await _overdue_invoice(session, reliability="80")
    # Fast-forward nothing: still escalates because due_date is far in the past.
    # Instead verify a near-current due date does NOT escalate.
    inv = await session.get(Invoice, invoice_id)
    inv.due_date = date.today()
    await session.flush()
    fired = await run_escalation_sweep(session, tenant_id)
    assert fired == 0
    inv = await session.get(Invoice, invoice_id)
    assert inv.state == InvoiceState.SENT.value
