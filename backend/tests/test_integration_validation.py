"""End-to-end validation flow against a REAL Postgres (blueprint Phase 1/2).

Unlike the rest of the suite, these exercise the live SQLAlchemy repository, the
event-bus persistence and the audit writer: they create a tenant/buyer/invoice,
run the orchestrator cascade, and assert the persisted invoice state,
``validation_result``, UBL XML, ASP status, ``events`` rows and
``audit_events`` rows — then roll everything back so nothing is left behind.

They are skipped automatically when no Postgres is reachable, so the default
offline suite still runs anywhere. Run them with the stack up:

    docker compose up -d postgres
    make test            # or: pytest -m integration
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
from app.core.enums import AspStatus, InvoiceState
from app.core.policy_defaults import DEFAULT_TENANT_POLICY
from app.db import _async_url
from app.orchestrator.service import process_event
from app.seed.generate import SUPPLIER, build_dataset

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    """A real DB session; schema ensured, transaction rolled back after the test."""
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


def _clean_invoice_payload() -> tuple[dict, list[dict]]:
    data = build_dataset(42)
    for inv in data.invoices:
        if data.ground_truth[inv["id"]].kind == "clean":
            return inv, data.docs_by_invoice[inv["id"]]
    raise AssertionError("no clean invoice")


async def _make_fixture(session: AsyncSession, *, corrupt: str | None = None):
    """Insert one tenant, buyer and invoice; return (tenant_id, invoice_id)."""
    from app.core.models import Buyer, Invoice, SupportingDoc, Tenant

    inv_payload, docs = _clean_invoice_payload()

    tenant = Tenant(
        name=f"IntegrationTest {uuid.uuid4()}",
        trn=SUPPLIER["trn"],
        tin=SUPPLIER["tin"],
        policy=dict(DEFAULT_TENANT_POLICY),
    )
    session.add(tenant)
    await session.flush()

    buyer = Buyer(
        tenant_id=tenant.id,
        name=f"Buyer {uuid.uuid4()}",
        trn="100222333444555",
        tin="1112223334",
        payment_terms_days=30,
    )
    session.add(buyer)
    await session.flush()

    lines = [dict(line) for line in inv_payload["lines"]]
    subtotal = Decimal(inv_payload["subtotal"])
    vat = Decimal(inv_payload["vat_amount"])
    total = Decimal(inv_payload["total"])
    if corrupt == "total":
        total = total + Decimal("100.00")  # breaks AE-R-013

    invoice = Invoice(
        tenant_id=tenant.id,
        buyer_id=buyer.id,
        number=f"INT-{uuid.uuid4().hex[:8]}",
        issue_date=date(2026, 2, 1),
        due_date=date(2026, 3, 3),
        currency="AED",
        subtotal=subtotal,
        vat_amount=vat,
        total=total,
        po_number=inv_payload["po_number"],
        dn_number=inv_payload["dn_number"],
        lines=lines,
    )
    session.add(invoice)
    await session.flush()

    po_qty_delta = 10 if corrupt == "mismatch" else 0
    for doc in docs:
        data = doc.get("data")
        if corrupt == "mismatch" and doc["type"] == "po" and data:
            data = {"lines": [dict(line) for line in data["lines"]]}
            data["lines"][0]["qty"] = int(data["lines"][0]["qty"]) + po_qty_delta
        session.add(
            SupportingDoc(
                tenant_id=tenant.id, invoice_id=invoice.id, type=doc["type"],
                number=doc.get("number"), data=data, source="seed",
            )
        )
    await session.flush()
    return tenant.id, invoice.id


async def _count_events(session: AsyncSession, tenant_id: uuid.UUID) -> dict[str, int]:
    from app.core.models import Event

    rows = await session.execute(
        select(Event.type, func.count())
        .where(Event.tenant_id == tenant_id)
        .group_by(Event.type)
    )
    return dict(rows.all())


async def test_clean_invoice_persists_full_trail_and_reaches_sent(
    session: AsyncSession,
) -> None:
    from app.core.events import EventType
    from app.core.models import AuditEvent, Invoice

    tenant_id, invoice_id = await _make_fixture(session)
    await process_event(
        session, tenant_id, EventType.INVOICE_VALIDATE_REQUESTED,
        {"invoice_id": str(invoice_id)},
    )

    inv = await session.get(Invoice, invoice_id)
    # State + persisted artefacts
    assert inv.state == InvoiceState.SENT.value
    assert inv.asp_status == AspStatus.ACCEPTED.value
    assert inv.validation_result is not None and inv.validation_result["passed"] is True
    assert inv.pint_ae_xml and "Invoice" in inv.pint_ae_xml
    assert inv.pint_ae_version

    # Events persisted for the whole cascade
    events = await _count_events(session, tenant_id)
    for expected in (
        EventType.INVOICE_VALIDATE_REQUESTED, EventType.VALIDATOR_RUN,
        EventType.VALIDATOR_PASSED, EventType.ASP_SUBMIT, EventType.ASP_ACCEPTED,
    ):
        assert str(expected) in events, (expected, events)

    # Audit rows: state transitions were recorded
    audit_count = await session.execute(
        select(func.count()).select_from(AuditEvent).where(
            AuditEvent.tenant_id == tenant_id,
            AuditEvent.kind == "state_transition",
        )
    )
    assert audit_count.scalar() >= 2  # DRAFT->VALIDATED and VALIDATED->SENT


async def test_pint_defect_fails_and_is_not_submitted(session: AsyncSession) -> None:
    from app.core.events import EventType
    from app.core.models import Invoice

    tenant_id, invoice_id = await _make_fixture(session, corrupt="total")
    await process_event(
        session, tenant_id, EventType.INVOICE_VALIDATE_REQUESTED,
        {"invoice_id": str(invoice_id)},
    )

    inv = await session.get(Invoice, invoice_id)
    assert inv.state == InvoiceState.VALIDATION_FAILED.value
    assert inv.asp_status == AspStatus.NOT_SENT.value
    assert inv.validation_result["passed"] is False
    codes = {f["rule_id"] for f in inv.validation_result["rule_findings"]}
    assert "AE-R-013" in codes

    events = await _count_events(session, tenant_id)
    assert str(EventType.VALIDATOR_FAILED) in events
    assert str(EventType.ASP_SUBMIT) not in events


async def test_po_mismatch_fails_validation(session: AsyncSession) -> None:
    from app.core.events import EventType
    from app.core.models import Invoice

    tenant_id, invoice_id = await _make_fixture(session, corrupt="mismatch")
    await process_event(
        session, tenant_id, EventType.INVOICE_VALIDATE_REQUESTED,
        {"invoice_id": str(invoice_id)},
    )

    inv = await session.get(Invoice, invoice_id)
    assert inv.state == InvoiceState.VALIDATION_FAILED.value
    assert inv.validation_result["mismatches"]
