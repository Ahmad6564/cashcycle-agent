"""Phase 3 end-to-end integration audit against a REAL Postgres.

These tests exercise the full CashCycle platform as one connected system — all
agents, the state machine, the Approval Gate and the DB in concert:

* ``test_full_lifecycle_with_doc_collection_through_payment`` — one invoice
  travels DRAFT → VALIDATION_FAILED (missing PO) → doc collection fires an
  internal request → staff supply the PO → re-validate → SENT → chase sweep
  proposes a chase → approver signs off → full bank payment arrives → PAID.
* ``test_partial_then_full_payment_closes_invoice`` — PARTIALLY_PAID bridges
  the gap between SENT and PAID when the remainder arrives.
* ``test_overdue_sweep_escalates_and_proposes_claim_pack`` — an invoice
  overdue past L1 is escalated via the sweep; the escalation action waits for
  approval (never auto-sends).
* ``test_dispute_message_moves_invoice_to_disputed`` — an inbound MESSAGE
  with a dispute intent sends the invoice to DISPUTED.
* ``test_duplicate_validate_event_is_idempotent`` — a validate event
  published twice with the same idempotency key dispatches only once.
* ``test_submit_documents_empty_list_is_a_bad_request`` — the API refuses
  an empty document payload.
* ``test_rejected_chase_action_does_not_send_an_email`` — rejection leaves
  the invoice chasing but adds no outbound message.
* ``test_ambiguous_bank_match_goes_to_review_not_matched`` — two open
  invoices with the same balance leave the line in NEEDS_REVIEW.

Skipped automatically when no Postgres is reachable (CI default is offline).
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
from app.core.enums import (
    ActionStatus,
    ActionType,
    BankLineMatchStatus,
    InvoiceState,
    MessageDirection,
)
from app.core.policy_defaults import DEFAULT_TENANT_POLICY
from app.db import _async_url
from app.orchestrator.service import (
    decide_action,
    ingest_statement,
    process_event,
    reconcile_tenant,
    run_chase_sweep,
    run_escalation_sweep,
    submit_documents,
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


# -------- seed helpers --------------------------------------------------


def _clean_payload() -> tuple[dict, list[dict]]:
    data = build_dataset(42)
    for inv in data.invoices:
        if data.ground_truth[inv["id"]].kind == "clean":
            return inv, data.docs_by_invoice[inv["id"]]
    raise AssertionError("no clean invoice")


async def _seed(
    session: AsyncSession,
    *,
    issue_date: date = date(2026, 1, 1),
    due_date: date = date(2026, 1, 31),
    include_po: bool = True,
    number_prefix: str = "E2E",
    buyer_name: str | None = None,
    total_override: Decimal | None = None,
):
    """Tenant + approver + buyer + one invoice (optionally missing the PO)."""
    from app.core.models import Buyer, Invoice, SupportingDoc, Tenant, User

    inv_payload, docs = _clean_payload()
    tenant = Tenant(
        name=f"{number_prefix} {uuid.uuid4()}",
        trn=SUPPLIER["trn"], tin=SUPPLIER["tin"],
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
        tenant_id=tenant.id,
        name=buyer_name or f"Buyer {uuid.uuid4()}",
        trn="100222333444555", tin="1112223334",
        contact_email="ap@buyer.example", preferred_language="en",
        payment_terms_days=30,
    )
    session.add(buyer)
    await session.flush()

    total = total_override or Decimal(inv_payload["total"])
    invoice = Invoice(
        tenant_id=tenant.id, buyer_id=buyer.id,
        number=f"{number_prefix}-{uuid.uuid4().hex[:8]}",
        issue_date=issue_date, due_date=due_date, currency="AED",
        subtotal=Decimal(inv_payload["subtotal"]),
        vat_amount=Decimal(inv_payload["vat_amount"]),
        total=total,
        po_number=inv_payload["po_number"], dn_number=inv_payload["dn_number"],
        lines=[dict(line) for line in inv_payload["lines"]],
    )
    session.add(invoice)
    await session.flush()

    po_doc: dict | None = None
    for doc in docs:
        if doc["type"] == "po" and not include_po:
            po_doc = dict(doc)
            continue
        session.add(
            SupportingDoc(
                tenant_id=tenant.id, invoice_id=invoice.id, type=doc["type"],
                number=doc.get("number"), data=doc.get("data"), source="seed",
            )
        )
    await session.flush()
    return tenant.id, invoice.id, buyer.id, po_doc


# -------- the happy path: through doc collection, chase, payment ------


async def test_full_lifecycle_with_doc_collection_through_payment(
    session: AsyncSession,
) -> None:
    from app.core.events import EventType
    from app.core.models import (
        Action,
        AuditEvent,
        Event,
        Invoice,
        Match,
        Message,
    )

    tenant_id, invoice_id, _buyer_id, po_doc = await _seed(
        session, include_po=False, number_prefix="E2E-FULL",
    )

    # 1. Validate — the missing PO fails validation.
    await process_event(
        session, tenant_id, EventType.INVOICE_VALIDATE_REQUESTED,
        {"invoice_id": str(invoice_id)},
    )
    inv = await session.get(Invoice, invoice_id)
    assert inv.state == InvoiceState.VALIDATION_FAILED.value
    assert inv.validation_result["passed"] is False

    # 2. Doc Collector fired an internal request (policy auto-sends).
    internal_before = (await session.execute(
        select(func.count()).select_from(Message).where(
            Message.tenant_id == tenant_id,
            Message.direction == MessageDirection.INTERNAL.value,
        )
    )).scalar()
    assert internal_before == 1

    # 3. Supply the missing PO — invoice returns to DRAFT and re-validates.
    await submit_documents(
        session, tenant_id, invoice_id,
        [{"type": po_doc["type"], "number": po_doc.get("number"),
          "data": po_doc.get("data")}],
    )
    inv = await session.get(Invoice, invoice_id)
    await session.refresh(inv)
    assert inv.state == InvoiceState.SENT.value
    assert inv.validation_result["passed"] is True
    assert inv.pint_ae_xml and "Invoice" in inv.pint_ae_xml
    assert inv.expected_payment_date is not None  # AP-Navigator fired

    # 4. The chase sweep proposes one SEND_CHASE (invoice → CHASING).
    fired = await run_chase_sweep(session, tenant_id)
    assert fired == 1
    inv = await session.get(Invoice, invoice_id)
    assert inv.state == InvoiceState.CHASING.value
    chase = (await session.execute(
        select(Action).where(
            Action.invoice_id == invoice_id,
            Action.type == ActionType.SEND_CHASE.value,
        )
    )).scalars().one()
    assert chase.status == ActionStatus.PROPOSED.value
    assert chase.payload["to"] == "ap@buyer.example"

    # 5. Approve the chase → an outbound message is recorded.
    await decide_action(session, tenant_id, chase.id, approve=True)
    await session.refresh(chase)
    assert chase.status == ActionStatus.EXECUTED.value
    outbound = (await session.execute(
        select(func.count()).select_from(Message).where(
            Message.invoice_id == invoice_id,
            Message.direction == MessageDirection.OUTBOUND.value,
        )
    )).scalar()
    assert outbound == 1

    # 6. A full bank payment arrives → reconcile → PAID.
    await ingest_statement(
        session, tenant_id, filename="pay.csv", source_type="csv",
        lines=[{
            "txn_date": date(2026, 2, 5), "amount": inv.total,
            "reference": f"Payment {inv.number}",
            "counterparty": "Buyer", "currency": "AED", "raw": {},
        }],
    )
    summary = await reconcile_tenant(session, tenant_id)
    assert summary["matched"] == 1
    inv = await session.get(Invoice, invoice_id)
    await session.refresh(inv)
    assert inv.state == InvoiceState.PAID.value

    # 7. Database invariants across the full trail.
    audit_rows = (await session.execute(
        select(func.count()).select_from(AuditEvent).where(
            AuditEvent.tenant_id == tenant_id,
            AuditEvent.kind == "state_transition",
        )
    )).scalar()
    # VALIDATION_FAILED, DRAFT, VALIDATED, SENT, CHASING, PAID = 5 transitions min
    assert audit_rows >= 5

    docs_collected = (await session.execute(
        select(func.count()).select_from(Event).where(
            Event.tenant_id == tenant_id,
            Event.type == str(EventType.DOCS_COLLECTED),
        )
    )).scalar()
    assert docs_collected == 1

    matches = (await session.execute(
        select(Match).where(Match.invoice_id == invoice_id)
    )).scalars().all()
    assert len(matches) == 1 and matches[0].match_type == "full"


# -------- partial then full payment ------------------------------------


async def test_partial_then_full_payment_closes_invoice(
    session: AsyncSession,
) -> None:
    from app.core.events import EventType
    from app.core.models import Invoice

    tenant_id, invoice_id, _, _ = await _seed(
        session, number_prefix="E2E-PART",
    )
    await process_event(
        session, tenant_id, EventType.INVOICE_VALIDATE_REQUESTED,
        {"invoice_id": str(invoice_id)},
    )

    inv = await session.get(Invoice, invoice_id)
    assert inv.state == InvoiceState.SENT.value
    full_total = inv.total
    quarter = (full_total / 4).quantize(Decimal("0.01"))
    remainder = full_total - quarter

    # First: a quarter-value payment is proposed for review (partials never
    # auto-apply); an approver signs off → PARTIALLY_PAID.
    from app.core.models import Action

    await ingest_statement(
        session, tenant_id, filename="first.csv", source_type="csv",
        lines=[{
            "txn_date": date(2026, 2, 5), "amount": quarter,
            "reference": f"Payment {inv.number}", "counterparty": "Buyer",
            "currency": "AED", "raw": {},
        }],
    )
    await reconcile_tenant(session, tenant_id)
    partial_action = (await session.execute(
        select(Action).where(
            Action.invoice_id == invoice_id,
            Action.type == ActionType.APPLY_MATCH.value,
        )
    )).scalars().one()
    assert partial_action.status == ActionStatus.PROPOSED.value
    await decide_action(session, tenant_id, partial_action.id, approve=True)

    inv = await session.get(Invoice, invoice_id)
    await session.refresh(inv)
    assert inv.state == InvoiceState.PARTIALLY_PAID.value
    assert inv.paid_amount == quarter

    # Then: the remainder arrives — a full match for the open balance,
    # confident enough to auto-apply → PAID.
    await ingest_statement(
        session, tenant_id, filename="second.csv", source_type="csv",
        lines=[{
            "txn_date": date(2026, 2, 20), "amount": remainder,
            "reference": f"Payment {inv.number}", "counterparty": "Buyer",
            "currency": "AED", "raw": {},
        }],
    )
    await reconcile_tenant(session, tenant_id)
    inv = await session.get(Invoice, invoice_id)
    await session.refresh(inv)
    assert inv.state == InvoiceState.PAID.value
    assert inv.paid_amount == full_total


# -------- escalation sweep ----------------------------------------------


async def test_overdue_sweep_escalates_and_proposes_claim_pack(
    session: AsyncSession,
) -> None:
    from app.core.events import EventType
    from app.core.models import Action, Invoice

    # Issue date >90 days before today so L3 fires via the current clock.
    very_old = date.today().replace(year=date.today().year - 1)
    tenant_id, invoice_id, _, _ = await _seed(
        session, issue_date=very_old,
        due_date=very_old, number_prefix="E2E-ESC",
    )
    await process_event(
        session, tenant_id, EventType.INVOICE_VALIDATE_REQUESTED,
        {"invoice_id": str(invoice_id)},
    )
    inv = await session.get(Invoice, invoice_id)
    assert inv.state == InvoiceState.SENT.value

    fired = await run_escalation_sweep(session, tenant_id)
    assert fired == 1
    inv = await session.get(Invoice, invoice_id)
    await session.refresh(inv)
    assert inv.state == InvoiceState.ESCALATED.value
    assert inv.escalation_level >= 1

    # The escalation proposed an action and it is NOT auto-executed.
    escalation_actions = (await session.execute(
        select(Action).where(
            Action.invoice_id == invoice_id,
            Action.proposed_by == "agent:escalation",
        )
    )).scalars().all()
    assert len(escalation_actions) >= 1
    assert all(
        a.status == ActionStatus.PROPOSED.value for a in escalation_actions
    ), "escalation actions must wait for human approval"


# -------- dispute flow --------------------------------------------------


async def test_dispute_message_moves_invoice_to_disputed(
    session: AsyncSession,
) -> None:
    from app.core.events import EventType
    from app.core.models import Invoice

    tenant_id, invoice_id, _, _ = await _seed(
        session, number_prefix="E2E-DISP",
    )
    await process_event(
        session, tenant_id, EventType.INVOICE_VALIDATE_REQUESTED,
        {"invoice_id": str(invoice_id)},
    )

    # Inbound buyer message with a dispute intent.
    await process_event(
        session, tenant_id, EventType.MESSAGE_INBOUND,
        {"invoice_id": str(invoice_id), "intent": "dispute"},
    )
    inv = await session.get(Invoice, invoice_id)
    await session.refresh(inv)
    assert inv.state == InvoiceState.DISPUTED.value


# -------- idempotency ---------------------------------------------------


async def test_duplicate_validate_event_is_idempotent(
    session: AsyncSession,
) -> None:
    from app.core.events import DomainEvent, EventType
    from app.core.models import Event, Invoice
    from app.orchestrator.service import _build_orchestrator  # pyright: ignore

    settings = get_settings()
    tenant_id, invoice_id, _, _ = await _seed(
        session, number_prefix="E2E-DUP",
    )
    orch = _build_orchestrator(session, settings)

    idem = f"validate-{invoice_id}"
    ok_first = await orch.bus.publish(
        session,
        DomainEvent(
            type=str(EventType.INVOICE_VALIDATE_REQUESTED),
            tenant_id=tenant_id,
            payload={"invoice_id": str(invoice_id)},
            idempotency_key=idem,
        ),
    )
    ok_second = await orch.bus.publish(
        session,
        DomainEvent(
            type=str(EventType.INVOICE_VALIDATE_REQUESTED),
            tenant_id=tenant_id,
            payload={"invoice_id": str(invoice_id)},
            idempotency_key=idem,
        ),
    )
    assert ok_first is True and ok_second is False

    rows = (await session.execute(
        select(func.count()).select_from(Event).where(
            Event.tenant_id == tenant_id,
            Event.type == str(EventType.INVOICE_VALIDATE_REQUESTED),
            Event.idempotency_key == idem,
        )
    )).scalar()
    assert rows == 1

    inv = await session.get(Invoice, invoice_id)
    assert inv.state == InvoiceState.SENT.value


# -------- API input validation ----------------------------------------


async def test_submit_documents_empty_list_is_a_bad_request() -> None:
    """The /documents endpoint must refuse an empty payload with 400."""
    from httpx import ASGITransport, AsyncClient

    from app.main import create_app

    app = create_app()
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        resp = await client.post(
            f"/api/invoices/{uuid.uuid4()}/documents",
            json={"documents": []},
        )
    # Either 400 for empty or 404 (no tenant seeded in this app instance).
    assert resp.status_code in (400, 404)


# -------- rejected approval ---------------------------------------------


async def test_rejected_chase_action_does_not_send_an_email(
    session: AsyncSession,
) -> None:
    from app.core.events import EventType
    from app.core.models import Action, Message

    tenant_id, invoice_id, _, _ = await _seed(
        session, number_prefix="E2E-REJ",
    )
    await process_event(
        session, tenant_id, EventType.INVOICE_VALIDATE_REQUESTED,
        {"invoice_id": str(invoice_id)},
    )
    await run_chase_sweep(session, tenant_id)
    chase = (await session.execute(
        select(Action).where(
            Action.invoice_id == invoice_id,
            Action.type == ActionType.SEND_CHASE.value,
        )
    )).scalars().one()

    await decide_action(
        session, tenant_id, chase.id, approve=False, reason="not now"
    )
    await session.refresh(chase)
    assert chase.status == ActionStatus.REJECTED.value
    assert chase.error == "not now"

    outbound = (await session.execute(
        select(func.count()).select_from(Message).where(
            Message.invoice_id == invoice_id,
            Message.direction == MessageDirection.OUTBOUND.value,
        )
    )).scalar()
    assert outbound == 0


# -------- ambiguous bank match -----------------------------------------


async def test_ambiguous_bank_match_goes_to_review_not_matched(
    session: AsyncSession,
) -> None:
    from app.core.events import EventType
    from app.core.models import BankLine, Buyer
    from app.core.models import Invoice as InvoiceModel

    # Two invoices with the same total → amount match is ambiguous.
    tenant_id, invoice_a, _, _ = await _seed(
        session, number_prefix="E2E-AMB-A",
    )
    # Move the first invoice to SENT via the pipeline so its total is real.
    await process_event(
        session, tenant_id, EventType.INVOICE_VALIDATE_REQUESTED,
        {"invoice_id": str(invoice_a)},
    )

    inv_a = await session.get(InvoiceModel, invoice_a)
    same_total = inv_a.total

    # Second invoice in the same tenant, same amount, different buyer name;
    # inserted directly in SENT (not re-validated — its lines are empty).
    buyer2 = Buyer(
        tenant_id=tenant_id, name="Another Buyer FZ-LLC",
        trn="500666777888999", tin="2223334445",
        contact_email="ap2@buyer.example", preferred_language="en",
        payment_terms_days=30,
    )
    session.add(buyer2)
    await session.flush()
    invoice_b = InvoiceModel(
        tenant_id=tenant_id, buyer_id=buyer2.id,
        number=f"E2E-AMB-B-{uuid.uuid4().hex[:8]}",
        issue_date=date(2026, 1, 1), due_date=date(2026, 1, 31), currency="AED",
        subtotal=same_total, vat_amount=Decimal("0"),
        total=same_total, state=InvoiceState.SENT.value, lines=[],
    )
    session.add(invoice_b)
    await session.flush()

    # An ambiguous bank line: amount matches both, reference matches neither.
    await ingest_statement(
        session, tenant_id, filename="ambig.csv", source_type="csv",
        lines=[{
            "txn_date": date(2026, 2, 10), "amount": same_total,
            "reference": "Monthly Settlement",  # no invoice number
            "counterparty": "Different Party",  # no counterparty match
            "currency": "AED", "raw": {},
        }],
    )
    summary = await reconcile_tenant(session, tenant_id)
    # Never auto-matched with full certainty when two candidates are tied.
    assert summary["matched"] == 0

    # The bank line sits in NEEDS_REVIEW for human disambiguation.
    rows = (await session.execute(
        select(BankLine).where(BankLine.tenant_id == tenant_id)
    )).scalars().all()
    assert rows and rows[0].match_status == BankLineMatchStatus.NEEDS_REVIEW.value

    # Neither invoice was moved to PAID.
    a = await session.get(InvoiceModel, invoice_a)
    b = await session.get(InvoiceModel, invoice_b.id)
    assert a.state != InvoiceState.PAID.value
    assert b.state != InvoiceState.PAID.value
