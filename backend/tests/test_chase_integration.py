"""End-to-end chase loop against a REAL Postgres (blueprint 5.3/5.4/6).

Flow: seed one overdue invoice -> validate (reaches SENT, prediction persisted)
-> run the chase sweep (invoice -> CHASING, a send_chase action proposed) ->
approve it (outbound message recorded, action executed). Skipped when no
Postgres is reachable; rolls back so nothing is left behind.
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
from app.core.enums import ActionStatus, ActionType, InvoiceState, MessageDirection
from app.core.policy_defaults import DEFAULT_TENANT_POLICY
from app.db import _async_url
from app.orchestrator.service import (
    decide_action,
    process_event,
    run_chase_sweep,
)
from app.seed.generate import SUPPLIER, build_dataset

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


def _clean_payload():
    data = build_dataset(42)
    for inv in data.invoices:
        if data.ground_truth[inv["id"]].kind == "clean":
            return inv, data.docs_by_invoice[inv["id"]]
    raise AssertionError("no clean invoice")


async def _seed_overdue_invoice(session: AsyncSession):
    """One tenant, approver, buyer and an overdue clean invoice."""
    from app.core.models import Buyer, Invoice, SupportingDoc, Tenant, User

    inv_payload, docs = _clean_payload()
    tenant = Tenant(
        name=f"Chase {uuid.uuid4()}", trn=SUPPLIER["trn"], tin=SUPPLIER["tin"],
        policy=dict(DEFAULT_TENANT_POLICY),
    )
    session.add(tenant)
    await session.flush()
    session.add(
        User(
            tenant_id=tenant.id, email=f"approver-{uuid.uuid4()}@x.example",
            name="Approver", role="approver", password_hash="x",
        )
    )
    buyer = Buyer(
        tenant_id=tenant.id, name=f"Buyer {uuid.uuid4()}", trn="100222333444555",
        tin="1112223334", contact_email="ap@buyer.example", preferred_language="en",
        payment_terms_days=30,
    )
    session.add(buyer)
    await session.flush()

    invoice = Invoice(
        tenant_id=tenant.id, buyer_id=buyer.id, number=f"CH-{uuid.uuid4().hex[:8]}",
        issue_date=date(2026, 1, 1), due_date=date(2026, 1, 31), currency="AED",
        subtotal=Decimal(inv_payload["subtotal"]),
        vat_amount=Decimal(inv_payload["vat_amount"]),
        total=Decimal(inv_payload["total"]), po_number=inv_payload["po_number"],
        dn_number=inv_payload["dn_number"], lines=inv_payload["lines"],
    )
    session.add(invoice)
    await session.flush()
    for doc in docs:
        session.add(
            SupportingDoc(
                tenant_id=tenant.id, invoice_id=invoice.id, type=doc["type"],
                number=doc.get("number"), data=doc.get("data"), source="seed",
            )
        )
    await session.flush()
    return tenant.id, invoice.id, buyer.id


async def test_full_chase_loop(session: AsyncSession) -> None:
    from app.core.events import EventType
    from app.core.models import Action, Buyer, Invoice, Message

    tenant_id, invoice_id, buyer_id = await _seed_overdue_invoice(session)

    # 1. Validate → SENT, with an AP-Navigator prediction and buyer reliability.
    await process_event(
        session, tenant_id, EventType.INVOICE_VALIDATE_REQUESTED,
        {"invoice_id": str(invoice_id)},
    )
    inv = await session.get(Invoice, invoice_id)
    assert inv.state == InvoiceState.SENT.value
    assert inv.expected_payment_date is not None
    buyer = await session.get(Buyer, buyer_id)
    assert buyer.reliability_score is not None

    # 2. Sweep → invoice starts being chased and a send_chase action is proposed.
    fired = await run_chase_sweep(session, tenant_id)
    assert fired == 1
    inv = await session.get(Invoice, invoice_id)
    assert inv.state == InvoiceState.CHASING.value

    actions = (
        await session.execute(
            select(Action).where(
                Action.tenant_id == tenant_id, Action.type == ActionType.SEND_CHASE.value
            )
        )
    ).scalars().all()
    assert len(actions) == 1
    chase = actions[0]
    assert chase.status == ActionStatus.PROPOSED.value  # default policy needs approval
    assert chase.payload["to"] == "ap@buyer.example"
    assert "INV" in chase.payload["subject"] or "CH-" in chase.payload["subject"]

    # 3. Approve → message recorded, action executed.
    await decide_action(session, tenant_id, chase.id, approve=True)
    refreshed = await session.get(Action, chase.id)
    assert refreshed.status == ActionStatus.EXECUTED.value

    msg_count = await session.execute(
        select(func.count()).select_from(Message).where(
            Message.invoice_id == invoice_id,
            Message.direction == MessageDirection.OUTBOUND.value,
        )
    )
    assert msg_count.scalar() == 1


async def test_sweep_dedups_while_a_chase_is_undecided(
    session: AsyncSession,
) -> None:
    """The sweep must not stack a second chase on an unresolved proposal."""
    from app.core.events import EventType
    from app.core.models import Action
    from app.orchestrator.service import decide_action

    tenant_id, invoice_id, _ = await _seed_overdue_invoice(session)
    await process_event(
        session, tenant_id, EventType.INVOICE_VALIDATE_REQUESTED,
        {"invoice_id": str(invoice_id)},
    )
    await run_chase_sweep(session, tenant_id)
    first = (
        await session.execute(
            select(func.count()).select_from(Action).where(
                Action.invoice_id == invoice_id,
                Action.type == ActionType.SEND_CHASE.value,
            )
        )
    ).scalar()
    assert first == 1

    # A second sweep with the first chase still PROPOSED → skipped (no dupe).
    await run_chase_sweep(session, tenant_id)
    assert (
        await session.execute(
            select(func.count()).select_from(Action).where(
                Action.invoice_id == invoice_id,
                Action.type == ActionType.SEND_CHASE.value,
            )
        )
    ).scalar() == 1

    # After the operator approves (or rejects) it, the sweep can advance to L1.
    chase = (await session.execute(
        select(Action).where(
            Action.invoice_id == invoice_id,
            Action.type == ActionType.SEND_CHASE.value,
        )
    )).scalars().one()
    await decide_action(session, tenant_id, chase.id, approve=True)
    await run_chase_sweep(session, tenant_id)
    assert (
        await session.execute(
            select(func.count()).select_from(Action).where(
                Action.invoice_id == invoice_id,
                Action.type == ActionType.SEND_CHASE.value,
            )
        )
    ).scalar() == 2
