"""Runtime assembly for the orchestrator.

Builds a per-request event bus + orchestrator from the session and settings,
and exposes the single entry point the API uses: :func:`validate_invoice`. A
fresh :class:`EventBus` is created per call so handlers never accumulate across
requests; the global bus is reserved for the long-running worker.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import TYPE_CHECKING

from app.adapters.asp_gateway import SimulatedAspGateway
from app.adapters.email import SmtpEmailAdapter
from app.agents.base import AnthropicLLMClient, LLMClient
from app.config import Settings, get_settings
from app.core.audit import AuditLogger
from app.core.events import DomainEvent, EventBus, EventType
from app.orchestrator.orchestrator import Orchestrator
from app.orchestrator.repository import InvoiceRepository, SqlInvoiceRepository

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


def build_llm_client(settings: Settings | None = None) -> LLMClient | None:
    """Anthropic client when configured; otherwise None (deterministic fallback)."""
    settings = settings or get_settings()
    if settings.llm_provider == "anthropic" and settings.anthropic_api_key:
        return AnthropicLLMClient(settings.anthropic_api_key, settings.llm_model)
    return None


async def process_event(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    event_type: str,
    payload: dict,
    *,
    repo: InvoiceRepository | None = None,
    settings: Settings | None = None,
) -> None:
    """Publish one event and let the orchestrator run the cascade to quiescence."""
    settings = settings or get_settings()
    orchestrator = _build_orchestrator(session, settings, repo)
    await orchestrator.bus.publish(
        session,
        DomainEvent(type=str(event_type), tenant_id=tenant_id, payload=payload),
    )


def _build_orchestrator(
    session: AsyncSession,
    settings: Settings,
    repo: InvoiceRepository | None = None,
) -> Orchestrator:
    orchestrator = Orchestrator(
        EventBus(),
        repo or SqlInvoiceRepository(session),
        audit=AuditLogger(session),
        llm=build_llm_client(settings),
        asp=SimulatedAspGateway(),
        email=SmtpEmailAdapter(settings.smtp_host, settings.smtp_port),
    )
    orchestrator.register()
    return orchestrator


async def run_chase_sweep(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    settings: Settings | None = None,
) -> int:
    """Fire all due chases for a tenant; returns how many chases were triggered."""
    from app.core import clock

    settings = settings or get_settings()
    orchestrator = _build_orchestrator(session, settings)
    # Honour the tenant's virtual clock so the demo's advance-clock takes effect.
    orchestrator.today = clock.today(tenant_id)
    return await orchestrator.run_chase_sweep(session, tenant_id)


async def run_escalation_sweep(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    settings: Settings | None = None,
) -> int:
    """Escalate overdue invoices past their next threshold; returns how many."""
    from app.core import clock

    settings = settings or get_settings()
    orchestrator = _build_orchestrator(session, settings)
    orchestrator.today = clock.today(tenant_id)
    return await orchestrator.run_escalation_sweep(session, tenant_id)


async def validate_invoice(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    invoice_id: uuid.UUID,
    *,
    settings: Settings | None = None,
) -> None:
    """Kick off validation for one invoice (DRAFT → … → SENT|VALIDATION_FAILED)."""
    await process_event(
        session,
        tenant_id,
        EventType.INVOICE_VALIDATE_REQUESTED,
        {"invoice_id": str(invoice_id)},
        settings=settings,
    )


async def build_report(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    today: date | None = None,
    persist: bool = False,
    with_narrative: bool = True,
    settings: Settings | None = None,
) -> dict:
    """Build the AR report (figures deterministic, narrative via LLM only)."""
    from app.agents.reporter import ReporterAgent
    from app.core import clock
    from app.core.audit import AuditLogger
    from app.core.pii import PiiMasker

    settings = settings or get_settings()
    today = today or clock.today(tenant_id)
    invoices = await _load_report_invoices(session, tenant_id)
    agent = ReporterAgent()
    if with_narrative:
        report = await agent.build(
            invoices, today, tenant_id=tenant_id,
            llm=build_llm_client(settings), masker=PiiMasker(),
            audit=AuditLogger(session),
        )
    else:
        report = agent.compute(invoices, today)
    if persist:
        await _save_kpi_snapshot(session, tenant_id, today, report)
    return report


async def _load_report_invoices(session: AsyncSession, tenant_id: uuid.UUID):
    from sqlalchemy import func, select

    from app.agents.reporter import ReportInvoice
    from app.core.models import BankLine, Buyer, Invoice, Match

    last_pay = (
        select(Match.invoice_id, func.max(BankLine.txn_date).label("last_pay"))
        .join(BankLine, BankLine.id == Match.bank_line_id)
        .where(Match.tenant_id == tenant_id)
        .group_by(Match.invoice_id)
        .subquery()
    )
    rows = await session.execute(
        select(Invoice, Buyer.name, Buyer.reliability_score, last_pay.c.last_pay)
        .join(Buyer, Buyer.id == Invoice.buyer_id)
        .outerjoin(last_pay, last_pay.c.invoice_id == Invoice.id)
        .where(Invoice.tenant_id == tenant_id)
    )
    return [
        ReportInvoice(
            id=inv.id, number=inv.number, buyer_id=inv.buyer_id, buyer_name=name,
            buyer_reliability=reliability, issue_date=inv.issue_date,
            due_date=inv.due_date, expected_payment_date=inv.expected_payment_date,
            total=inv.total, paid_amount=inv.paid_amount, short_amount=inv.short_amount,
            state=inv.state, last_payment_date=last,
        )
        for inv, name, reliability, last in rows.all()
    ]


async def _save_kpi_snapshot(
    session: AsyncSession, tenant_id: uuid.UUID, today: date, report: dict
) -> None:
    from sqlalchemy import select

    from app.core.models import KpiSnapshot

    metrics = {
        "kpis": report["kpis"], "aging": report["aging"],
        "forecast_13w": report["forecast_13w"], "narrative": report.get("narrative"),
    }
    existing = await session.execute(
        select(KpiSnapshot).where(
            KpiSnapshot.tenant_id == tenant_id, KpiSnapshot.as_of == today,
            KpiSnapshot.series == "current",
        )
    )
    row = existing.scalar_one_or_none()
    if row is None:
        session.add(
            KpiSnapshot(
                tenant_id=tenant_id, as_of=today, series="current", metrics=metrics
            )
        )
    else:
        row.metrics = metrics
    await session.flush()


async def create_invoice(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    payload: dict,
    validate_now: bool = True,
    settings: Settings | None = None,
) -> uuid.UUID:
    """Create a DRAFT invoice from an API payload and optionally validate.

    Returns the new invoice id. Raises ``ValueError`` for business-rule
    problems (unknown buyer, duplicate number); the caller rolls back on any
    exception. When ``validate_now`` is True (the default) the function
    publishes ``invoice.validate_requested`` after inserting, so the FSM
    cascades the invoice to ``SENT`` or ``VALIDATION_FAILED`` in the same
    transaction.
    """
    from datetime import date as _date
    from decimal import Decimal

    from sqlalchemy import select

    from app.core.models import Buyer, Invoice, SupportingDoc

    settings = settings or get_settings()

    def _as_date(value) -> _date:
        if isinstance(value, _date):
            return value
        return _date.fromisoformat(str(value))

    buyer_id = uuid.UUID(str(payload["buyer_id"]))
    buyer = await session.get(Buyer, buyer_id)
    if buyer is None or buyer.tenant_id != tenant_id:
        raise ValueError(f"Buyer {buyer_id} not found for this tenant.")

    number = str(payload["number"]).strip()
    if not number:
        raise ValueError("Invoice number is required.")
    existing = await session.execute(
        select(Invoice.id).where(
            Invoice.tenant_id == tenant_id, Invoice.number == number
        )
    )
    if existing.first() is not None:
        raise ValueError(f"Invoice number {number!r} already exists for this tenant.")

    lines = [dict(line) for line in payload.get("lines", [])]
    if not lines:
        raise ValueError("At least one invoice line is required.")

    invoice = Invoice(
        tenant_id=tenant_id, buyer_id=buyer_id, number=number,
        issue_date=_as_date(payload["issue_date"]),
        due_date=_as_date(payload["due_date"]),
        currency=payload.get("currency", "AED"),
        subtotal=Decimal(str(payload["subtotal"])),
        vat_amount=Decimal(str(payload["vat_amount"])),
        total=Decimal(str(payload["total"])),
        retention_amount=Decimal(str(payload.get("retention_amount", "0"))),
        po_number=payload.get("po_number"),
        dn_number=payload.get("dn_number"),
        lines=lines,
    )
    session.add(invoice)
    await session.flush()

    for doc in payload.get("supporting_docs", []) or []:
        session.add(
            SupportingDoc(
                tenant_id=tenant_id, invoice_id=invoice.id,
                type=str(doc.get("type")), number=doc.get("number"),
                data=doc.get("data"), source="upload",
            )
        )
    await session.flush()

    if validate_now:
        await validate_invoice(session, tenant_id, invoice.id, settings=settings)
    return invoice.id


async def submit_documents(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    invoice_id: uuid.UUID,
    docs: list[dict],
    *,
    settings: Settings | None = None,
) -> int:
    """Attach collected documents and re-run validation. Returns docs added."""
    settings = settings or get_settings()
    repo = SqlInvoiceRepository(session)
    count = await repo.add_supporting_docs(tenant_id, invoice_id, docs)
    await process_event(
        session, tenant_id, EventType.DOCS_COLLECTED,
        {"invoice_id": str(invoice_id)}, settings=settings,
    )
    return count


async def ingest_statement(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    filename: str,
    source_type: str,
    lines: list[dict],
    meta: dict | None = None,
) -> tuple[uuid.UUID, int]:
    """Persist a bank statement and its lines. Returns (statement_id, count)."""
    repo = SqlInvoiceRepository(session)
    statement_id = await repo.create_statement(tenant_id, filename, source_type, meta)
    rows = await repo.add_bank_lines(tenant_id, statement_id, lines)
    return statement_id, len(rows)


async def reconcile_tenant(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    statement_id: uuid.UUID | None = None,
    settings: Settings | None = None,
) -> dict[str, int]:
    """Match all unmatched bank lines for a tenant to open invoices."""
    settings = settings or get_settings()
    orchestrator = _build_orchestrator(session, settings)
    return await orchestrator.reconcile(session, tenant_id, statement_id=statement_id)


async def decide_action(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    action_id: uuid.UUID,
    *,
    approve: bool,
    reason: str | None = None,
    settings: Settings | None = None,
):
    """Approve or reject one action through the Approval Gate (with executor)."""
    settings = settings or get_settings()
    from sqlalchemy import select

    from app.core.enums import UserRole
    from app.core.models import Action, User

    action = await session.get(Action, action_id)
    if action is None or action.tenant_id != tenant_id:
        return None

    orchestrator = _build_orchestrator(session, settings)
    gate = orchestrator.build_gate(session)

    approver = await session.execute(
        select(User)
        .where(User.tenant_id == tenant_id, User.role == UserRole.APPROVER.value)
        .limit(1)
    )
    user = approver.scalar_one_or_none()
    if user is None:
        raise RuntimeError("No approver user for this tenant (run `make seed`).")

    if approve:
        await gate.approve(action, user)
    else:
        await gate.reject(action, user, reason or "rejected")
    return action


async def get_default_tenant_id(session: AsyncSession) -> uuid.UUID | None:
    """Single-tenant demo helper: the seeded tenant. Real auth arrives later."""
    from sqlalchemy import select

    from app.core.models import Tenant

    result = await session.execute(select(Tenant.id).order_by(Tenant.created_at).limit(1))
    row = result.first()
    return row[0] if row else None


__all__ = [
    "build_llm_client",
    "build_report",
    "create_invoice",
    "decide_action",
    "get_default_tenant_id",
    "ingest_statement",
    "process_event",
    "reconcile_tenant",
    "run_chase_sweep",
    "run_escalation_sweep",
    "submit_documents",
    "validate_invoice",
]
