"""Phase 4A integration audit against a REAL Postgres.

Covers the new API surface and the integration gaps closed in Phase 4A:

* ``POST /api/invoices`` — happy path: creating an invoice with
  supporting docs runs the Validator cascade and reaches ``SENT`` in one call.
* ``POST /api/invoices`` input validation — unknown buyer → 400,
  duplicate number → 400, no lines → 422.
* ``POST /api/messages/inbound`` — a buyer "promise" reply moves the invoice
  to ``PROMISED``; the inbound message is PII-masked and the
  ``message.inbound`` event is published.
* ``POST /api/messages/inbound`` — a ``dispute`` intent moves the invoice to
  ``DISPUTED`` and the dispute re-validation handler updates
  ``validation_result`` with ``dispute_review: True`` without changing state.
* ``GET  /api/events`` — the activity feed reflects the real event trail and
  supports filtering by invoice and type.
* ``X-Tenant-ID`` tenant resolution — a bogus tenant id is rejected 404 so
  the default-tenant fallback doesn't silently leak data across tenants.

Skipped automatically when no Postgres is reachable; rolls back so nothing
persists.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings
from app.core.enums import InvoiceState, MessageDirection
from app.core.policy_defaults import DEFAULT_TENANT_POLICY
from app.db import _async_url, get_session
from app.main import create_app
from app.orchestrator.service import process_event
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


def _clean_payload() -> tuple[dict, list[dict]]:
    data = build_dataset(42)
    for inv in data.invoices:
        if data.ground_truth[inv["id"]].kind == "clean":
            return inv, data.docs_by_invoice[inv["id"]]
    raise AssertionError("no clean invoice")


async def _seed_tenant(session: AsyncSession):
    """One tenant + approver + buyer, no invoices. Returns (tenant, buyer)."""
    from app.core.models import Buyer, Tenant, User

    tenant = Tenant(
        name=f"P4A {uuid.uuid4()}",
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
        tenant_id=tenant.id, name=f"Buyer {uuid.uuid4()}",
        trn="100222333444555", tin="1112223334",
        contact_email="ap@buyer.example", preferred_language="en",
        payment_terms_days=30,
    )
    session.add(buyer)
    await session.flush()
    return tenant, buyer


def _client_with_session(session: AsyncSession) -> AsyncClient:
    """Build an httpx client whose FastAPI app shares the test's session."""
    app = create_app()

    async def _override():
        yield session

    app.dependency_overrides[get_session] = _override
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test",
    )


# -------- POST /api/invoices -------------------------------------------


async def test_create_invoice_runs_validation_cascade_and_reaches_sent(
    session: AsyncSession,
) -> None:
    tenant, buyer = await _seed_tenant(session)
    inv_payload, docs = _clean_payload()

    body = {
        "buyer_id": str(buyer.id),
        "number": f"API-{uuid.uuid4().hex[:8]}",
        "issue_date": "2026-02-01",
        "due_date": "2026-03-03",
        "currency": "AED",
        "subtotal": inv_payload["subtotal"],
        "vat_amount": inv_payload["vat_amount"],
        "total": inv_payload["total"],
        "po_number": inv_payload["po_number"],
        "dn_number": inv_payload["dn_number"],
        "lines": inv_payload["lines"],
        "supporting_docs": [
            {"type": d["type"], "number": d.get("number"), "data": d.get("data")}
            for d in docs
        ],
        "validate_now": True,
    }

    async with _client_with_session(session) as client:
        resp = await client.post(
            "/api/invoices", json=body,
            headers={"X-Tenant-ID": str(tenant.id)},
        )
    assert resp.status_code == 201, resp.text
    detail = resp.json()
    # Dump the validation_result if the assertion below fails, to speed up triage.
    assert detail["state"] == InvoiceState.SENT.value, (
        detail.get("validation_result")
    )
    assert detail["validation_result"]["passed"] is True
    assert detail["pint_ae_version"]


async def test_create_invoice_rejects_unknown_buyer(session: AsyncSession) -> None:
    tenant, _ = await _seed_tenant(session)
    body = _minimal_invoice_body(buyer_id=uuid.uuid4())
    async with _client_with_session(session) as client:
        resp = await client.post(
            "/api/invoices", json=body,
            headers={"X-Tenant-ID": str(tenant.id)},
        )
    assert resp.status_code == 400
    assert "Buyer" in resp.json()["detail"]


async def test_create_invoice_rejects_duplicate_number(
    session: AsyncSession,
) -> None:
    tenant, buyer = await _seed_tenant(session)
    body = _minimal_invoice_body(buyer_id=buyer.id, number="DUP-1")
    async with _client_with_session(session) as client:
        first = await client.post(
            "/api/invoices", json=body,
            headers={"X-Tenant-ID": str(tenant.id)},
        )
        assert first.status_code == 201
        second = await client.post(
            "/api/invoices", json=body,
            headers={"X-Tenant-ID": str(tenant.id)},
        )
    assert second.status_code == 400
    assert "already exists" in second.json()["detail"]


async def test_create_invoice_requires_at_least_one_line(
    session: AsyncSession,
) -> None:
    tenant, buyer = await _seed_tenant(session)
    body = _minimal_invoice_body(buyer_id=buyer.id, number="NOLINES")
    body["lines"] = []
    async with _client_with_session(session) as client:
        resp = await client.post(
            "/api/invoices", json=body,
            headers={"X-Tenant-ID": str(tenant.id)},
        )
    assert resp.status_code == 422  # Pydantic rejects empty lines list


# -------- POST /api/messages/inbound -----------------------------------


async def test_inbound_promise_moves_invoice_to_promised(
    session: AsyncSession,
) -> None:
    from app.core.events import EventType
    from app.core.models import Event, Invoice, Message

    tenant, buyer = await _seed_tenant(session)
    body = _seed_invoice_body(buyer_id=buyer.id, number="PROMISE-1")
    async with _client_with_session(session) as client:
        create_resp = await client.post(
            "/api/invoices", json=body,
            headers={"X-Tenant-ID": str(tenant.id)},
        )
        assert create_resp.status_code == 201, create_resp.text
        assert create_resp.json()["state"] == InvoiceState.SENT.value
        invoice_id = create_resp.json()["id"]

        inbound = await client.post(
            "/api/messages/inbound",
            json={
                "invoice_id": invoice_id, "channel": "email",
                "subject": "Re: payment",
                "body": "We will pay by 10 March. Call me on 050-1234567.",
                "intent": "promise",
            },
            headers={"X-Tenant-ID": str(tenant.id)},
        )
    assert inbound.status_code == 201
    out = inbound.json()
    assert out["direction"] == "inbound"
    assert "050-1234567" not in (out["body_masked"] or "")  # PII masked

    msg = (await session.execute(
        select(Message).where(Message.id == uuid.UUID(out["id"]))
    )).scalar_one()
    assert "050-1234567" in (msg.body or "")  # raw body preserved
    assert msg.direction == MessageDirection.INBOUND.value

    inv = await session.get(Invoice, uuid.UUID(invoice_id))
    await session.refresh(inv)
    assert inv.state == InvoiceState.PROMISED.value

    inbound_events = (await session.execute(
        select(func.count()).select_from(Event).where(
            Event.tenant_id == tenant.id,
            Event.type == str(EventType.MESSAGE_INBOUND),
        )
    )).scalar()
    assert inbound_events == 1


async def test_inbound_dispute_moves_to_disputed_and_rebuilds_validation(
    session: AsyncSession,
) -> None:
    from app.core.models import Invoice

    tenant, buyer = await _seed_tenant(session)
    body = _seed_invoice_body(buyer_id=buyer.id, number="DISPUTE-1")
    async with _client_with_session(session) as client:
        create_resp = await client.post(
            "/api/invoices", json=body,
            headers={"X-Tenant-ID": str(tenant.id)},
        )
        assert create_resp.status_code == 201, create_resp.text
        invoice_id = create_resp.json()["id"]

        inbound = await client.post(
            "/api/messages/inbound",
            json={
                "invoice_id": invoice_id, "channel": "email",
                "body": "Line 3 quantity is wrong, please rectify.",
                "intent": "dispute",
            },
            headers={"X-Tenant-ID": str(tenant.id)},
        )
    assert inbound.status_code == 201, inbound.text
    inv = await session.get(Invoice, uuid.UUID(invoice_id))
    await session.refresh(inv)
    assert inv.state == InvoiceState.DISPUTED.value
    # The dispute handler re-validated and stamped the snapshot.
    assert inv.validation_result.get("dispute_review") is True


async def test_inbound_rejects_bad_channel(session: AsyncSession) -> None:
    tenant, buyer = await _seed_tenant(session)
    body = _minimal_invoice_body(buyer_id=buyer.id, number="CH-BAD")
    async with _client_with_session(session) as client:
        create_resp = await client.post(
            "/api/invoices", json=body,
            headers={"X-Tenant-ID": str(tenant.id)},
        )
        invoice_id = create_resp.json()["id"]

        resp = await client.post(
            "/api/messages/inbound",
            json={
                "invoice_id": invoice_id, "channel": "carrier-pigeon",
                "body": "hello", "intent": "promise",
            },
            headers={"X-Tenant-ID": str(tenant.id)},
        )
    assert resp.status_code == 400
    assert "channel" in resp.json()["detail"]


# -------- GET /api/events ----------------------------------------------


async def test_events_endpoint_filters_by_invoice_and_type(
    session: AsyncSession,
) -> None:
    from app.core.events import EventType

    tenant, buyer = await _seed_tenant(session)
    body = _seed_invoice_body(buyer_id=buyer.id, number="EVT-1")
    async with _client_with_session(session) as client:
        create_resp = await client.post(
            "/api/invoices", json=body,
            headers={"X-Tenant-ID": str(tenant.id)},
        )
        assert create_resp.status_code == 201, create_resp.text
        invoice_id = create_resp.json()["id"]

        # Unfiltered: at least one event.
        feed = await client.get(
            "/api/events",
            headers={"X-Tenant-ID": str(tenant.id)},
        )
        assert feed.status_code == 200
        all_events = feed.json()
        assert len(all_events) >= 1
        # Each entry is JSON-serialisable with the expected shape.
        for entry in all_events:
            assert {"id", "type", "payload", "status", "occurred_at"} <= set(entry)

        # Filter by invoice_id.
        filtered = await client.get(
            f"/api/events?invoice_id={invoice_id}",
            headers={"X-Tenant-ID": str(tenant.id)},
        )
        assert filtered.status_code == 200
        for entry in filtered.json():
            assert entry["payload"].get("invoice_id") == invoice_id

        # Filter by type.
        validate_only = await client.get(
            f"/api/events?type={EventType.INVOICE_VALIDATE_REQUESTED}",
            headers={"X-Tenant-ID": str(tenant.id)},
        )
        assert validate_only.status_code == 200
        assert all(
            e["type"] == str(EventType.INVOICE_VALIDATE_REQUESTED)
            for e in validate_only.json()
        )


# -------- Tenant isolation ---------------------------------------------


async def test_unknown_tenant_header_returns_404(session: AsyncSession) -> None:
    """A bogus X-Tenant-ID must never silently fall through to the default."""
    await _seed_tenant(session)  # a real tenant exists so the fallback could kick in
    async with _client_with_session(session) as client:
        resp = await client.get(
            "/api/invoices",
            headers={"X-Tenant-ID": str(uuid.uuid4())},
        )
    assert resp.status_code == 404
    assert "Tenant" in resp.json()["detail"]


# -------- VALIDATOR_RERUN_AGAINST_DISPUTE direct test ------------------


async def test_messages_api_never_exposes_raw_body_only_masked(
    session: AsyncSession,
) -> None:
    """GET /api/messages must return the masked body and nothing raw.

    Raw bodies live in the database for the operator's audit trail only; any
    code path that goes through the API layer sees ``body_masked`` and no
    field named ``body``.
    """
    tenant, buyer = await _seed_tenant(session)
    body_doc = _seed_invoice_body(buyer_id=buyer.id, number="PII-API-1")
    async with _client_with_session(session) as client:
        create = await client.post(
            "/api/invoices", json=body_doc,
            headers={"X-Tenant-ID": str(tenant.id)},
        )
        invoice_id = create.json()["id"]
        inbound = await client.post(
            "/api/messages/inbound",
            json={
                "invoice_id": invoice_id, "channel": "email",
                "body": "PII inside: 050-1234567 and john@example.com",
                "intent": "query",
            },
            headers={"X-Tenant-ID": str(tenant.id)},
        )
        assert inbound.status_code == 201
        listing = await client.get(
            f"/api/messages?invoice_id={invoice_id}",
            headers={"X-Tenant-ID": str(tenant.id)},
        )
    assert listing.status_code == 200
    rows = listing.json()
    assert rows and all(
        "body" not in r or r.get("body") is None for r in rows
    ), "raw body must not be present in the API response"
    assert all(
        "050-1234567" not in (r.get("body_masked") or "") for r in rows
    ), "phone-number PII must not leak into body_masked"


async def test_has_pending_action_dedup_matrix(session: AsyncSession) -> None:
    """Direct repo check of the dedup predicate across every action status.

    The sweep calls ``repo.has_pending_action`` to decide whether to skip an
    invoice. This test is a focused unit of that predicate: the dedup blocks
    while the earlier chase is PROPOSED or APPROVED and releases on REJECTED,
    EXECUTED, FAILED or EDITED — matching the Approval Gate's semantics.
    """
    from app.core.enums import ActionStatus, ActionType, RiskLevel
    from app.core.models import Action, Buyer, Invoice, Tenant

    tenant = Tenant(
        name=f"Dedup {uuid.uuid4()}", trn=SUPPLIER["trn"], tin=SUPPLIER["tin"],
        policy=dict(DEFAULT_TENANT_POLICY),
    )
    session.add(tenant)
    await session.flush()
    buyer = Buyer(
        tenant_id=tenant.id, name="Buyer FZ", trn="100222333444555",
        tin="1112223334", payment_terms_days=30,
    )
    session.add(buyer)
    await session.flush()
    invoice = Invoice(
        tenant_id=tenant.id, buyer_id=buyer.id,
        number=f"DEDUP-{uuid.uuid4().hex[:8]}",
        issue_date=date(2026, 1, 1), due_date=date(2026, 1, 31), currency="AED",
        subtotal=Decimal("1000"), vat_amount=Decimal("50"), total=Decimal("1050"),
        state=InvoiceState.CHASING.value, lines=[],
    )
    session.add(invoice)
    await session.flush()

    from app.orchestrator.repository import SqlInvoiceRepository

    repo = SqlInvoiceRepository(session)

    # No actions → not pending.
    assert await repo.has_pending_action(invoice.id, ActionType.SEND_CHASE.value) is False

    blocking = {ActionStatus.PROPOSED, ActionStatus.APPROVED}
    non_blocking = {
        ActionStatus.REJECTED, ActionStatus.EXECUTED,
        ActionStatus.FAILED, ActionStatus.EDITED,
    }
    for status in list(blocking) + list(non_blocking):
        action = Action(
            tenant_id=tenant.id, invoice_id=invoice.id, buyer_id=buyer.id,
            type=ActionType.SEND_CHASE.value, risk_level=RiskLevel.LOW.value,
            requires_approval=True, status=status.value,
            proposed_by="test", payload={"level": "L0"},
        )
        session.add(action)
        await session.flush()
        pending = await repo.has_pending_action(
            invoice.id, ActionType.SEND_CHASE.value
        )
        assert pending is (status in blocking), (
            f"{status.value}: expected pending={status in blocking}, got {pending}"
        )
        # Clean up before the next status so each row is tested in isolation.
        await session.delete(action)
        await session.flush()


async def test_promise_check_still_fires_when_scheduled_externally(
    session: AsyncSession,
) -> None:
    """A scheduler-published TIMER_PROMISE_CHECK still moves PROMISED → CHASING.

    Phase 4A removed the *synchronous* emission of this event from the
    ``promise-made`` transition. The trigger itself remains: the FSM still
    accepts TIMER_PROMISE_CHECK from PROMISED and routes to CHASING when
    the invoice is not yet paid. This test guarantees nothing regressed.
    """
    from app.core.events import EventType
    from app.core.models import Invoice

    tenant, buyer = await _seed_tenant(session)
    body = _seed_invoice_body(buyer_id=buyer.id, number="SCHED-1")
    async with _client_with_session(session) as client:
        create = await client.post(
            "/api/invoices", json=body,
            headers={"X-Tenant-ID": str(tenant.id)},
        )
        assert create.status_code == 201, create.text
        invoice_id = uuid.UUID(create.json()["id"])

        inbound = await client.post(
            "/api/messages/inbound",
            json={
                "invoice_id": str(invoice_id), "channel": "email",
                "body": "Will pay next week.", "intent": "promise",
            },
            headers={"X-Tenant-ID": str(tenant.id)},
        )
        assert inbound.status_code == 201, inbound.text

    inv = await session.get(Invoice, invoice_id)
    await session.refresh(inv)
    assert inv.state == InvoiceState.PROMISED.value

    # Simulate a scheduler firing the timer later.
    await process_event(
        session, tenant.id, EventType.TIMER_PROMISE_CHECK,
        {"invoice_id": str(invoice_id)},
    )
    inv = await session.get(Invoice, invoice_id)
    await session.refresh(inv)
    # Not paid yet → broken → back to CHASING.
    assert inv.state == InvoiceState.CHASING.value


async def test_dispute_rerun_handler_marks_validation_result(
    session: AsyncSession,
) -> None:
    from app.core.events import EventType
    from app.core.models import Invoice

    tenant, buyer = await _seed_tenant(session)
    body = _seed_invoice_body(buyer_id=buyer.id, number="RERUN-1")
    async with _client_with_session(session) as client:
        create = await client.post(
            "/api/invoices", json=body,
            headers={"X-Tenant-ID": str(tenant.id)},
        )
        invoice_id = uuid.UUID(create.json()["id"])

    # Direct fire of the dispute re-validation event — no state change expected.
    inv = await session.get(Invoice, invoice_id)
    starting_state = inv.state
    await process_event(
        session, tenant.id, EventType.VALIDATOR_RERUN_AGAINST_DISPUTE,
        {"invoice_id": str(invoice_id)},
    )
    inv = await session.get(Invoice, invoice_id)
    await session.refresh(inv)
    assert inv.state == starting_state
    assert inv.validation_result.get("dispute_review") is True


# -------- helpers -------------------------------------------------------


def _seed_invoice_body(
    *, buyer_id: uuid.UUID, number: str,
) -> dict:
    """A full seeded invoice payload — PINT-consistent, with its docs, and set
    to ``validate_now=True`` so the response reflects the SENT state."""
    inv_payload, docs = _clean_payload()
    return {
        "buyer_id": str(buyer_id),
        "number": number,
        "issue_date": "2026-02-01",
        "due_date": "2026-03-03",
        "currency": "AED",
        "subtotal": inv_payload["subtotal"],
        "vat_amount": inv_payload["vat_amount"],
        "total": inv_payload["total"],
        "po_number": inv_payload["po_number"],
        "dn_number": inv_payload["dn_number"],
        "lines": [dict(line) for line in inv_payload["lines"]],
        "supporting_docs": [
            {"type": d["type"], "number": d.get("number"), "data": d.get("data")}
            for d in docs
        ],
        "validate_now": True,
    }


def _minimal_invoice_body(
    *, buyer_id: uuid.UUID, number: str = "MIN-1",
) -> dict:
    """A tiny but PINT-consistent payload for creation tests."""
    subtotal = Decimal("1000.00")
    vat = (subtotal * Decimal("0.05")).quantize(Decimal("0.01"))
    total = subtotal + vat
    return {
        "buyer_id": str(buyer_id),
        "number": number,
        "issue_date": date(2026, 2, 1).isoformat(),
        "due_date": date(2026, 3, 3).isoformat(),
        "currency": "AED",
        "subtotal": str(subtotal),
        "vat_amount": str(vat),
        "total": str(total),
        "po_number": "PO-MIN-1",
        "dn_number": "DN-MIN-1",
        "lines": [
            {
                "description": "Consulting hours",
                "qty": "10",
                "unit_price": "100.00",
                "vat_rate": "5",
                "line_total": "1000.00",
            }
        ],
        "supporting_docs": [],
        # Skip auto-validation so these tests don't require complete seed data.
        "validate_now": False,
    }
