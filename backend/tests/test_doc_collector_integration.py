"""Doc Collector end-to-end against a REAL Postgres (blueprint Phase 2, 5.2).

Flow under test:

1. A clean invoice is seeded *without* its purchase order → validation fails on
   the PO/DN match and the invoice lands in ``VALIDATION_FAILED``.
2. The ``doc_collector.run`` effect fires; the Doc Collector proposes an internal
   "missing documents" request which auto-sends (policy default), persisting an
   INTERNAL ``Message``.
3. Staff supply the missing PO via ``submit_documents``; ``docs.collected`` returns
   the invoice to ``DRAFT`` and re-validation cascades to ``SENT``.

Skipped automatically when no Postgres is reachable.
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
from app.core.enums import InvoiceState, MessageDirection
from app.core.policy_defaults import DEFAULT_TENANT_POLICY
from app.db import _async_url
from app.orchestrator.service import process_event, submit_documents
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


def _clean_invoice_payload() -> tuple[dict, list[dict]]:
    data = build_dataset(42)
    for inv in data.invoices:
        if data.ground_truth[inv["id"]].kind == "clean":
            return inv, data.docs_by_invoice[inv["id"]]
    raise AssertionError("no clean invoice")


async def _make_fixture_without_po(session: AsyncSession):
    """Seed a clean invoice but hold back its PO; return ids + the PO doc dict."""
    from app.core.models import Buyer, Invoice, SupportingDoc, Tenant

    inv_payload, docs = _clean_invoice_payload()

    tenant = Tenant(
        name=f"DocCollectorTest {uuid.uuid4()}",
        trn=SUPPLIER["trn"], tin=SUPPLIER["tin"],
        policy=dict(DEFAULT_TENANT_POLICY),
    )
    session.add(tenant)
    await session.flush()

    buyer = Buyer(
        tenant_id=tenant.id, name=f"Buyer {uuid.uuid4()}",
        trn="100222333444555", tin="1112223334", payment_terms_days=30,
    )
    session.add(buyer)
    await session.flush()

    invoice = Invoice(
        tenant_id=tenant.id, buyer_id=buyer.id,
        number=f"DC-{uuid.uuid4().hex[:8]}",
        issue_date=date(2026, 2, 1), due_date=date(2026, 3, 3), currency="AED",
        subtotal=Decimal(inv_payload["subtotal"]),
        vat_amount=Decimal(inv_payload["vat_amount"]),
        total=Decimal(inv_payload["total"]),
        po_number=inv_payload["po_number"], dn_number=inv_payload["dn_number"],
        lines=[dict(line) for line in inv_payload["lines"]],
    )
    session.add(invoice)
    await session.flush()

    po_doc: dict | None = None
    for doc in docs:
        if doc["type"] == "po":
            po_doc = dict(doc)  # hold back — this is what staff will supply later
            continue
        session.add(
            SupportingDoc(
                tenant_id=tenant.id, invoice_id=invoice.id, type=doc["type"],
                number=doc.get("number"), data=doc.get("data"), source="seed",
            )
        )
    await session.flush()
    assert po_doc is not None, "seed invoice had no PO to hold back"
    return tenant.id, invoice.id, po_doc


async def _internal_messages(session: AsyncSession, tenant_id: uuid.UUID) -> int:
    from app.core.models import Message

    rows = await session.execute(
        select(func.count()).select_from(Message).where(
            Message.tenant_id == tenant_id,
            Message.direction == MessageDirection.INTERNAL.value,
        )
    )
    return rows.scalar() or 0


async def test_missing_po_triggers_request_then_submission_revalidates(
    session: AsyncSession,
) -> None:
    from app.core.events import EventType
    from app.core.models import Event, Invoice

    tenant_id, invoice_id, po_doc = await _make_fixture_without_po(session)

    # 1. Validate → fails on the missing PO.
    await process_event(
        session, tenant_id, EventType.INVOICE_VALIDATE_REQUESTED,
        {"invoice_id": str(invoice_id)},
    )
    inv = await session.get(Invoice, invoice_id)
    assert inv.state == InvoiceState.VALIDATION_FAILED.value
    assert inv.validation_result["passed"] is False

    # 2. Doc Collector fired and auto-sent an internal "missing docs" request.
    doc_runs = await session.execute(
        select(func.count()).select_from(Event).where(
            Event.tenant_id == tenant_id,
            Event.type == str(EventType.DOC_COLLECTOR_RUN),
        )
    )
    assert doc_runs.scalar() >= 1
    assert await _internal_messages(session, tenant_id) == 1

    # 3. Staff supply the PO → docs.collected → auto re-validation to SENT.
    added = await submit_documents(
        session, tenant_id, invoice_id,
        [{"type": po_doc["type"], "number": po_doc.get("number"),
          "data": po_doc.get("data")}],
    )
    assert added == 1

    inv = await session.get(Invoice, invoice_id)
    await session.refresh(inv)
    assert inv.state == InvoiceState.SENT.value
    assert inv.validation_result["passed"] is True

    # The DOCS_COLLECTED event was recorded in the trail.
    collected = await session.execute(
        select(func.count()).select_from(Event).where(
            Event.tenant_id == tenant_id,
            Event.type == str(EventType.DOCS_COLLECTED),
        )
    )
    assert collected.scalar() >= 1
