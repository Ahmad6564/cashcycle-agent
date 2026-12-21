"""Runtime orchestrator cascade (the Phase 1 loop, closed). No database.

Drives the real EventBus + Orchestrator + state machine + Validator + simulated
ASP against an in-memory repository, asserting a clean invoice ends SENT and a
defective/mismatched one ends VALIDATION_FAILED — the whole DRAFT → … chain,
without Postgres.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from app.adapters.asp_gateway import SimulatedAspGateway
from app.core.enums import InvoiceState
from app.core.events import DomainEvent, EventBus, EventType
from app.core.policy_defaults import DEFAULT_TENANT_POLICY
from app.orchestrator.orchestrator import Orchestrator
from app.orchestrator.repository import InvoiceView, MemoryInvoiceRepository
from app.seed.generate import build_dataset

TENANT = uuid.uuid4()


class _FakeResult:
    def first(self) -> None:
        return None


class _FakeSession:
    """Satisfies EventBus persistence without a database."""

    async def execute(self, *args, **kwargs) -> _FakeResult:
        return _FakeResult()

    def add(self, obj) -> None:
        pass

    async def flush(self) -> None:
        pass


class _FakeAudit:
    def __init__(self) -> None:
        self.transitions: list[tuple[str, str]] = []

    async def log_state_transition(self, *, from_state, to_state, **kw) -> None:
        self.transitions.append((from_state, to_state))

    async def log_llm_call(self, **kw) -> None:
        pass

    async def log_action_decision(self, **kw) -> None:
        pass

    async def log_action_executed(self, **kw) -> None:
        pass


def _view_from_seed(inv: dict, docs: list[dict]) -> InvoiceView:
    return InvoiceView(
        id=uuid.UUID(inv["id"]),
        tenant_id=TENANT,
        buyer_id=uuid.uuid4(),
        number=inv["number"] or "BLANK",
        issue_date=_safe(inv["issue_date"]),
        due_date=_safe(inv["due_date"]),
        currency=inv["currency"],
        subtotal=Decimal(inv["subtotal"]),
        vat_amount=Decimal(inv["vat_amount"]),
        total=Decimal(inv["total"]),
        retention_amount=Decimal(inv["retention_amount"]),
        paid_amount=Decimal("0"),
        escalation_level=0,
        state=InvoiceState.DRAFT.value,
        po_number=inv.get("po_number"),
        dn_number=inv.get("dn_number"),
        lines=inv["lines"],
        supplier=inv["supplier"],
        buyer=inv["buyer"],
        supporting_docs=docs,
        policy=dict(DEFAULT_TENANT_POLICY),
    )


def _safe(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return date(2026, 1, 6)


async def _run(
    inv: dict, docs: list[dict]
) -> tuple[InvoiceView, MemoryInvoiceRepository, _FakeAudit]:
    view = _view_from_seed(inv, docs)
    repo = MemoryInvoiceRepository([view])
    audit = _FakeAudit()
    bus = EventBus()
    orch = Orchestrator(
        bus, repo, audit=audit, llm=None,
        asp=SimulatedAspGateway(), today=date(2026, 6, 1),
    )
    orch.register()
    await bus.publish(
        _FakeSession(),
        DomainEvent(
            type=EventType.INVOICE_VALIDATE_REQUESTED,
            tenant_id=TENANT,
            payload={"invoice_id": str(view.id)},
        ),
    )
    return view, repo, audit


def _first_of(kind: str):
    data = build_dataset(42)
    for inv in data.invoices:
        if data.ground_truth[inv["id"]].kind == kind:
            return inv, data.docs_by_invoice[inv["id"]]
    raise AssertionError(f"no {kind} invoice")


async def test_clean_invoice_flows_to_sent_and_asp_accepts() -> None:
    inv, docs = _first_of("clean")
    view, repo, audit = await _run(inv, docs)

    assert view.state == InvoiceState.SENT.value
    assert repo.validation_saved[view.id]["passed"] is True
    assert repo.asp_saved[view.id]["status"] == "accepted"
    assert (InvoiceState.DRAFT.value, InvoiceState.VALIDATED.value) in audit.transitions
    assert (InvoiceState.VALIDATED.value, InvoiceState.SENT.value) in audit.transitions


async def test_pint_defect_stops_at_validation_failed() -> None:
    inv, docs = _first_of("pint_defect")
    view, repo, _audit = await _run(inv, docs)

    assert view.state == InvoiceState.VALIDATION_FAILED.value
    assert repo.validation_saved[view.id]["passed"] is False
    assert view.id not in repo.asp_saved  # never submitted


async def test_po_dn_mismatch_stops_at_validation_failed() -> None:
    inv, docs = _first_of("po_dn_mismatch")
    view, repo, _ = await _run(inv, docs)

    assert view.state == InvoiceState.VALIDATION_FAILED.value
    assert repo.validation_saved[view.id]["mismatches"]


def test_app_registers_invoice_routes() -> None:
    from app.main import create_app

    paths = create_app().openapi()["paths"]
    assert "/api/invoices" in paths
    assert "/api/invoices/{invoice_id}" in paths
    assert "/api/invoices/{invoice_id}/validate" in paths
