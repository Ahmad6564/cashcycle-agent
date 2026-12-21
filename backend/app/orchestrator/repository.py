"""Invoice data access for the orchestrator (runtime loop).

The orchestrator never touches the ORM directly. It works through
:class:`InvoiceRepository`, which hands back a plain :class:`InvoiceView` (no
lazy-loading, no session leakage) and accepts narrow mutations. Two
implementations exist: :class:`SqlInvoiceRepository` for the running app and
:class:`MemoryInvoiceRepository` for tests, so the whole event cascade can be
exercised without a database.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Protocol

from app.core.clock import days_between
from app.core.enums import InvoiceState
from app.core.state_machine import TransitionContext

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

# Supplier postal address is master data not yet on the tenant table; the demo
# tenant trades from Dubai. A later migration will move this onto `tenants`.
_DEFAULT_SUPPLIER_ADDRESS = {"emirate": "Dubai", "city": "Dubai"}


@dataclass
class ChaseCandidate:
    """Lightweight row used by the chase sweep."""

    id: uuid.UUID
    number: str
    state: str
    due_date: date
    total: Decimal
    paid_amount: Decimal
    buyer_id: uuid.UUID


@dataclass
class OverdueCandidate:
    """Lightweight row used by the escalation sweep."""

    id: uuid.UUID
    state: str
    due_date: date
    total: Decimal
    paid_amount: Decimal
    escalation_level: int
    buyer_id: uuid.UUID


@dataclass
class BankLineRow:
    """A bank statement line for the Reconciler."""

    id: uuid.UUID
    amount: Decimal
    reference: str | None
    counterparty: str | None
    txn_date: date
    currency: str
    statement_id: uuid.UUID | None


@dataclass
class OpenInvoiceRow:
    """An unpaid invoice offered to the matcher as a candidate."""

    id: uuid.UUID
    number: str
    total: Decimal
    paid_amount: Decimal
    retention_amount: Decimal
    buyer_name: str
    expected_payment_date: date | None


@dataclass
class InvoiceView:
    """Everything the orchestrator and agents need about one invoice."""

    id: uuid.UUID
    tenant_id: uuid.UUID
    buyer_id: uuid.UUID
    number: str
    issue_date: date
    due_date: date
    currency: str
    subtotal: Decimal
    vat_amount: Decimal
    total: Decimal
    retention_amount: Decimal
    paid_amount: Decimal
    escalation_level: int
    state: str
    po_number: str | None
    dn_number: str | None
    lines: list[dict[str, Any]]
    supplier: dict[str, Any]
    buyer: dict[str, Any]
    supporting_docs: list[dict[str, Any]] = field(default_factory=list)
    policy: dict[str, Any] = field(default_factory=dict)
    validation_result: dict[str, Any] | None = None

    def canonical(self) -> dict[str, Any]:
        """The canonical invoice dict consumed by the Validator and ASP."""
        return {
            "id": str(self.id),
            "number": self.number,
            "issue_date": self.issue_date.isoformat() if self.issue_date else "",
            "due_date": self.due_date.isoformat() if self.due_date else "",
            "currency": self.currency,
            "subtotal": str(self.subtotal),
            "vat_amount": str(self.vat_amount),
            "total": str(self.total),
            "retention_amount": str(self.retention_amount),
            "po_number": self.po_number,
            "dn_number": self.dn_number,
            "lines": self.lines,
            "supplier": self.supplier,
            "buyer": self.buyer,
        }

    def transition_context(self, today: date) -> TransitionContext:
        escalation = self.policy.get("escalation", {}) if self.policy else {}
        overdue = days_between(self.due_date, today) if self.due_date else 0
        return TransitionContext(
            state=self.state,
            total=self.total,
            paid_amount=self.paid_amount,
            retention_amount=self.retention_amount,
            escalation_level=self.escalation_level,
            days_overdue=max(0, overdue),
            is_disputed=self.state == InvoiceState.DISPUTED.value,
            l1_days=int(escalation.get("l1_days_overdue", 7)),
            l2_days=int(escalation.get("l2_days_overdue", 21)),
            l3_days=int(escalation.get("l3_days_overdue", 45)),
        )


class InvoiceRepository(Protocol):
    async def get_view(self, invoice_id: uuid.UUID) -> InvoiceView | None: ...
    async def set_state(
        self, invoice_id: uuid.UUID, state: str, escalation_level: int | None
    ) -> None: ...
    async def save_validation(
        self, invoice_id: uuid.UUID, result: dict[str, Any], xml: str, version: str
    ) -> None: ...
    async def add_supporting_docs(
        self, tenant_id: uuid.UUID, invoice_id: uuid.UUID, docs: list[dict[str, Any]]
    ) -> int: ...
    async def save_asp(
        self, invoice_id: uuid.UUID, status: str, response: dict[str, Any]
    ) -> None: ...
    async def save_prediction(
        self, invoice_id: uuid.UUID, expected_payment_date: date | None
    ) -> None: ...
    async def update_buyer(
        self, buyer_id: uuid.UUID, reliability: Any, ap_profile: dict[str, Any]
    ) -> None: ...
    async def count_actions(self, invoice_id: uuid.UUID, action_type: str) -> int: ...
    async def has_pending_action(
        self, invoice_id: uuid.UUID, action_type: str
    ) -> bool: ...
    async def list_chaseable(self, tenant_id: uuid.UUID) -> list[ChaseCandidate]: ...
    async def create_statement(
        self, tenant_id: uuid.UUID, filename: str, source_type: str,
        meta: dict[str, Any] | None,
    ) -> uuid.UUID: ...
    async def add_bank_lines(
        self, tenant_id: uuid.UUID, statement_id: uuid.UUID, lines: list[dict[str, Any]]
    ) -> list[BankLineRow]: ...
    async def list_unmatched_lines(
        self, tenant_id: uuid.UUID, statement_id: uuid.UUID | None = None
    ) -> list[BankLineRow]: ...
    async def list_open_invoices(self, tenant_id: uuid.UUID) -> list[OpenInvoiceRow]: ...
    async def set_line_status(self, line_id: uuid.UUID, status: str) -> None: ...
    async def apply_match(
        self, line_id: uuid.UUID, invoice_id: uuid.UUID, amount_applied: Decimal,
        confidence: float, method: str, match_type: str,
    ) -> dict[str, Any]: ...
    async def list_overdue(self, tenant_id: uuid.UUID) -> list[OverdueCandidate]: ...
    async def get_tenant_policy(self, tenant_id: uuid.UUID) -> dict[str, Any]: ...


class SqlInvoiceRepository:
    """Repository backed by the live async SQLAlchemy session."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_view(self, invoice_id: uuid.UUID) -> InvoiceView | None:
        from sqlalchemy import select

        from app.core.models import Buyer, Invoice, SupportingDoc, Tenant

        inv = await self._session.get(Invoice, invoice_id)
        if inv is None:
            return None
        buyer = await self._session.get(Buyer, inv.buyer_id)
        tenant = await self._session.get(Tenant, inv.tenant_id)
        docs_result = await self._session.execute(
            select(SupportingDoc).where(SupportingDoc.invoice_id == invoice_id)
        )
        docs = [
            {"type": d.type, "number": d.number, "data": d.data}
            for d in docs_result.scalars().all()
        ]
        policy = dict(tenant.policy) if tenant and tenant.policy else {}
        supplier = {
            "name": tenant.name if tenant else "",
            "trn": tenant.trn if tenant else "",
            "tin": tenant.tin if tenant else "",
            "address": policy.get("supplier_address", _DEFAULT_SUPPLIER_ADDRESS),
        }
        buyer_dict = {
            "name": buyer.name if buyer else "",
            "trn": buyer.trn if buyer else "",
            "tin": buyer.tin if buyer else "",
            "contact_email": buyer.contact_email if buyer else None,
            "preferred_language": buyer.preferred_language if buyer else None,
            "payment_terms_days": buyer.payment_terms_days if buyer else 30,
            "ap_profile": dict(buyer.ap_profile) if buyer and buyer.ap_profile else {},
            "reliability_score": (
                str(buyer.reliability_score)
                if buyer and buyer.reliability_score is not None
                else None
            ),
        }
        return InvoiceView(
            id=inv.id,
            tenant_id=inv.tenant_id,
            buyer_id=inv.buyer_id,
            number=inv.number,
            issue_date=inv.issue_date,
            due_date=inv.due_date,
            currency=inv.currency,
            subtotal=inv.subtotal,
            vat_amount=inv.vat_amount,
            total=inv.total,
            retention_amount=inv.retention_amount,
            paid_amount=inv.paid_amount,
            escalation_level=inv.escalation_level,
            state=inv.state,
            po_number=inv.po_number,
            dn_number=inv.dn_number,
            lines=inv.lines,
            supplier=supplier,
            buyer=buyer_dict,
            supporting_docs=docs,
            policy=policy,
            validation_result=inv.validation_result,
        )

    async def set_state(
        self, invoice_id: uuid.UUID, state: str, escalation_level: int | None
    ) -> None:
        from app.core.clock import now
        from app.core.models import Invoice

        inv = await self._session.get(Invoice, invoice_id)
        if inv is None:
            return
        inv.state = state
        inv.state_updated_at = now()
        if escalation_level is not None:
            inv.escalation_level = escalation_level
        await self._session.flush()

    async def save_validation(
        self, invoice_id: uuid.UUID, result: dict[str, Any], xml: str, version: str
    ) -> None:
        from app.core.models import Invoice

        inv = await self._session.get(Invoice, invoice_id)
        if inv is None:
            return
        inv.validation_result = result
        inv.pint_ae_xml = xml
        inv.pint_ae_version = version
        await self._session.flush()

    async def add_supporting_docs(
        self, tenant_id: uuid.UUID, invoice_id: uuid.UUID, docs: list[dict[str, Any]]
    ) -> int:
        from app.core.enums import DocSource
        from app.core.models import SupportingDoc

        count = 0
        for doc in docs:
            self._session.add(
                SupportingDoc(
                    tenant_id=tenant_id, invoice_id=invoice_id,
                    type=str(doc.get("type")), number=doc.get("number"),
                    data=doc.get("data"), source=DocSource.COLLECTED.value,
                )
            )
            count += 1
        await self._session.flush()
        return count

    async def save_asp(
        self, invoice_id: uuid.UUID, status: str, response: dict[str, Any]
    ) -> None:
        from app.core.models import Invoice

        inv = await self._session.get(Invoice, invoice_id)
        if inv is None:
            return
        inv.asp_status = status
        inv.asp_response = response
        await self._session.flush()

    async def save_prediction(
        self, invoice_id: uuid.UUID, expected_payment_date: date | None
    ) -> None:
        from app.core.models import Invoice

        inv = await self._session.get(Invoice, invoice_id)
        if inv is None:
            return
        inv.expected_payment_date = expected_payment_date
        await self._session.flush()

    async def update_buyer(
        self, buyer_id: uuid.UUID, reliability: Any, ap_profile: dict[str, Any]
    ) -> None:
        from decimal import Decimal

        from app.core.models import Buyer

        buyer = await self._session.get(Buyer, buyer_id)
        if buyer is None:
            return
        if reliability is not None:
            buyer.reliability_score = Decimal(str(reliability))
        buyer.ap_profile = ap_profile
        await self._session.flush()

    async def count_actions(self, invoice_id: uuid.UUID, action_type: str) -> int:
        from sqlalchemy import func, select

        from app.core.models import Action

        result = await self._session.execute(
            select(func.count())
            .select_from(Action)
            .where(Action.invoice_id == invoice_id, Action.type == action_type)
        )
        return int(result.scalar() or 0)

    async def has_pending_action(
        self, invoice_id: uuid.UUID, action_type: str
    ) -> bool:
        """True if a ``proposed`` or ``approved`` action of this type exists."""
        from sqlalchemy import select

        from app.core.enums import ActionStatus
        from app.core.models import Action

        pending = {ActionStatus.PROPOSED.value, ActionStatus.APPROVED.value}
        result = await self._session.execute(
            select(Action.id).where(
                Action.invoice_id == invoice_id,
                Action.type == action_type,
                Action.status.in_(pending),
            ).limit(1)
        )
        return result.first() is not None

    async def list_chaseable(self, tenant_id: uuid.UUID) -> list[ChaseCandidate]:
        from sqlalchemy import select

        from app.core.enums import InvoiceState
        from app.core.models import Invoice

        chaseable = {
            InvoiceState.SENT.value,
            InvoiceState.ACKNOWLEDGED.value,
            InvoiceState.CHASING.value,
        }
        result = await self._session.execute(
            select(Invoice).where(
                Invoice.tenant_id == tenant_id, Invoice.state.in_(chaseable)
            )
        )
        return [
            ChaseCandidate(
                id=inv.id, number=inv.number, state=inv.state, due_date=inv.due_date,
                total=inv.total, paid_amount=inv.paid_amount, buyer_id=inv.buyer_id,
            )
            for inv in result.scalars().all()
        ]

    # --- Reconciler (blueprint 5.5) --------------------------------------
    async def create_statement(
        self, tenant_id: uuid.UUID, filename: str, source_type: str,
        meta: dict[str, Any] | None,
    ) -> uuid.UUID:
        from app.core.models import BankStatement

        stmt = BankStatement(
            tenant_id=tenant_id, filename=filename, source_type=source_type,
            ingest_meta=meta,
        )
        self._session.add(stmt)
        await self._session.flush()
        return stmt.id

    async def add_bank_lines(
        self, tenant_id: uuid.UUID, statement_id: uuid.UUID, lines: list[dict[str, Any]]
    ) -> list[BankLineRow]:
        from app.core.models import BankLine

        rows: list[BankLineRow] = []
        for line in lines:
            bl = BankLine(
                tenant_id=tenant_id, statement_id=statement_id,
                txn_date=line["txn_date"], value_date=line.get("value_date"),
                amount=line["amount"], currency=line.get("currency", "AED"),
                reference=line.get("reference"),
                counterparty_raw=line.get("counterparty"),
                raw=line.get("raw"),
            )
            self._session.add(bl)
            await self._session.flush()
            rows.append(_bank_line_row(bl))
        return rows

    async def list_unmatched_lines(
        self, tenant_id: uuid.UUID, statement_id: uuid.UUID | None = None
    ) -> list[BankLineRow]:
        from sqlalchemy import select

        from app.core.enums import BankLineMatchStatus
        from app.core.models import BankLine

        stmt = select(BankLine).where(
            BankLine.tenant_id == tenant_id,
            BankLine.match_status == BankLineMatchStatus.UNMATCHED.value,
        )
        if statement_id is not None:
            stmt = stmt.where(BankLine.statement_id == statement_id)
        stmt = stmt.order_by(BankLine.txn_date)
        result = await self._session.execute(stmt)
        return [_bank_line_row(bl) for bl in result.scalars().all()]

    async def list_open_invoices(self, tenant_id: uuid.UUID) -> list[OpenInvoiceRow]:
        from sqlalchemy import select

        from app.core.enums import InvoiceState
        from app.core.models import Buyer, Invoice

        open_states = {
            InvoiceState.SENT.value, InvoiceState.ACKNOWLEDGED.value,
            InvoiceState.CHASING.value, InvoiceState.PROMISED.value,
            InvoiceState.PARTIALLY_PAID.value, InvoiceState.ESCALATED.value,
            InvoiceState.DISPUTED.value,
        }
        result = await self._session.execute(
            select(Invoice, Buyer.name)
            .join(Buyer, Buyer.id == Invoice.buyer_id)
            .where(
                Invoice.tenant_id == tenant_id,
                Invoice.state.in_(open_states),
                Invoice.paid_amount < Invoice.total,
            )
        )
        return [
            OpenInvoiceRow(
                id=inv.id, number=inv.number, total=inv.total,
                paid_amount=inv.paid_amount, retention_amount=inv.retention_amount,
                buyer_name=name, expected_payment_date=inv.expected_payment_date,
            )
            for inv, name in result.all()
        ]

    async def set_line_status(self, line_id: uuid.UUID, status: str) -> None:
        from app.core.models import BankLine

        line = await self._session.get(BankLine, line_id)
        if line is not None:
            line.match_status = status
            await self._session.flush()

    async def apply_match(
        self, line_id: uuid.UUID, invoice_id: uuid.UUID, amount_applied: Decimal,
        confidence: float, method: str, match_type: str,
    ) -> dict[str, Any]:
        from app.core.enums import BankLineMatchStatus
        from app.core.models import BankLine, Invoice, Match

        invoice = await self._session.get(Invoice, invoice_id)
        line = await self._session.get(BankLine, line_id)
        if invoice is None or line is None:
            return {}

        self._session.add(
            Match(
                tenant_id=invoice.tenant_id, bank_line_id=line_id, invoice_id=invoice_id,
                amount_applied=amount_applied, confidence=Decimal(str(confidence)),
                method=method, match_type=match_type,
            )
        )
        invoice.paid_amount = invoice.paid_amount + amount_applied
        if match_type == "short":
            invoice.short_amount = invoice.total - invoice.paid_amount
        line.match_status = BankLineMatchStatus.MATCHED.value
        await self._session.flush()
        return {
            "paid_amount": invoice.paid_amount,
            "total": invoice.total,
            "retention_amount": invoice.retention_amount,
        }


    async def list_overdue(self, tenant_id: uuid.UUID) -> list[OverdueCandidate]:
        from sqlalchemy import select

        from app.core.enums import InvoiceState
        from app.core.models import Invoice

        open_states = {
            InvoiceState.SENT.value, InvoiceState.ACKNOWLEDGED.value,
            InvoiceState.CHASING.value, InvoiceState.PROMISED.value,
            InvoiceState.PARTIALLY_PAID.value, InvoiceState.ESCALATED.value,
        }
        result = await self._session.execute(
            select(Invoice).where(
                Invoice.tenant_id == tenant_id,
                Invoice.state.in_(open_states),
                Invoice.paid_amount < Invoice.total,
            )
        )
        return [
            OverdueCandidate(
                id=inv.id, state=inv.state, due_date=inv.due_date, total=inv.total,
                paid_amount=inv.paid_amount, escalation_level=inv.escalation_level,
                buyer_id=inv.buyer_id,
            )
            for inv in result.scalars().all()
        ]

    async def get_tenant_policy(self, tenant_id: uuid.UUID) -> dict[str, Any]:
        from app.core.models import Tenant

        tenant = await self._session.get(Tenant, tenant_id)
        return dict(tenant.policy) if tenant and tenant.policy else {}


def _bank_line_row(bl) -> BankLineRow:
    return BankLineRow(
        id=bl.id, amount=bl.amount, reference=bl.reference,
        counterparty=bl.counterparty_raw, txn_date=bl.txn_date,
        currency=bl.currency, statement_id=bl.statement_id,
    )


class MemoryInvoiceRepository:
    """In-memory repository for tests. Seed it with one or more InvoiceViews."""

    def __init__(self, views: list[InvoiceView] | None = None) -> None:
        self._views: dict[uuid.UUID, InvoiceView] = {v.id: v for v in (views or [])}
        self.validation_saved: dict[uuid.UUID, dict[str, Any]] = {}
        self.asp_saved: dict[uuid.UUID, dict[str, Any]] = {}
        self.predictions: dict[uuid.UUID, date | None] = {}
        self.buyer_updates: dict[uuid.UUID, dict[str, Any]] = {}
        self.action_counts: dict[tuple[uuid.UUID, str], int] = {}
        self.bank_lines: list[BankLineRow] = []
        self.line_status: dict[uuid.UUID, str] = {}
        self.matches_applied: list[dict[str, Any]] = []

    def add(self, view: InvoiceView) -> None:
        self._views[view.id] = view

    async def get_view(self, invoice_id: uuid.UUID) -> InvoiceView | None:
        return self._views.get(invoice_id)

    async def set_state(
        self, invoice_id: uuid.UUID, state: str, escalation_level: int | None
    ) -> None:
        view = self._views[invoice_id]
        view.state = state
        if escalation_level is not None:
            view.escalation_level = escalation_level

    async def save_validation(
        self, invoice_id: uuid.UUID, result: dict[str, Any], xml: str, version: str
    ) -> None:
        self.validation_saved[invoice_id] = result
        self._views[invoice_id].policy.setdefault("_xml", xml)

    async def save_asp(
        self, invoice_id: uuid.UUID, status: str, response: dict[str, Any]
    ) -> None:
        self.asp_saved[invoice_id] = {"status": status, "response": response}

    async def add_supporting_docs(
        self, tenant_id: uuid.UUID, invoice_id: uuid.UUID, docs: list[dict[str, Any]]
    ) -> int:
        view = self._views.get(invoice_id)
        if view is not None:
            view.supporting_docs.extend(docs)
        return len(docs)

    async def save_prediction(
        self, invoice_id: uuid.UUID, expected_payment_date: date | None
    ) -> None:
        self.predictions[invoice_id] = expected_payment_date

    async def update_buyer(
        self, buyer_id: uuid.UUID, reliability: Any, ap_profile: dict[str, Any]
    ) -> None:
        self.buyer_updates[buyer_id] = {
            "reliability": reliability, "ap_profile": ap_profile
        }

    async def count_actions(self, invoice_id: uuid.UUID, action_type: str) -> int:
        return self.action_counts.get((invoice_id, action_type), 0)

    async def has_pending_action(
        self, invoice_id: uuid.UUID, action_type: str
    ) -> bool:
        # The memory repo is for unit tests of agents, not the gate — callers
        # that need dedup should set this via ``action_counts`` or override.
        return False

    async def list_chaseable(self, tenant_id: uuid.UUID) -> list[ChaseCandidate]:
        chaseable = {"SENT", "ACKNOWLEDGED", "CHASING"}
        out: list[ChaseCandidate] = []
        for v in self._views.values():
            if v.tenant_id == tenant_id and v.state in chaseable:
                out.append(
                    ChaseCandidate(
                        id=v.id, number=v.number, state=v.state, due_date=v.due_date,
                        total=v.total, paid_amount=v.paid_amount, buyer_id=v.buyer_id,
                    )
                )
        return out

    # --- Reconciler (in-memory; simple but functional) -------------------
    async def create_statement(
        self, tenant_id: uuid.UUID, filename: str, source_type: str,
        meta: dict[str, Any] | None,
    ) -> uuid.UUID:
        return uuid.uuid4()

    async def add_bank_lines(
        self, tenant_id: uuid.UUID, statement_id: uuid.UUID, lines: list[dict[str, Any]]
    ) -> list[BankLineRow]:
        rows = [
            BankLineRow(
                id=uuid.uuid4(), amount=line["amount"], reference=line.get("reference"),
                counterparty=line.get("counterparty"), txn_date=line["txn_date"],
                currency=line.get("currency", "AED"), statement_id=statement_id,
            )
            for line in lines
        ]
        self.bank_lines.extend(rows)
        return rows

    async def list_unmatched_lines(
        self, tenant_id: uuid.UUID, statement_id: uuid.UUID | None = None
    ) -> list[BankLineRow]:
        return [r for r in self.bank_lines if self.line_status.get(r.id) != "matched"]

    async def list_open_invoices(self, tenant_id: uuid.UUID) -> list[OpenInvoiceRow]:
        open_states = {"SENT", "ACKNOWLEDGED", "CHASING", "PROMISED", "PARTIALLY_PAID"}
        return [
            OpenInvoiceRow(
                id=v.id, number=v.number, total=v.total, paid_amount=v.paid_amount,
                retention_amount=v.retention_amount,
                buyer_name=(v.buyer or {}).get("name", ""),
                expected_payment_date=None,
            )
            for v in self._views.values()
            if v.tenant_id == tenant_id and v.state in open_states
            and v.paid_amount < v.total
        ]

    async def set_line_status(self, line_id: uuid.UUID, status: str) -> None:
        self.line_status[line_id] = status

    async def apply_match(
        self, line_id: uuid.UUID, invoice_id: uuid.UUID, amount_applied: Decimal,
        confidence: float, method: str, match_type: str,
    ) -> dict[str, Any]:
        view = self._views[invoice_id]
        view.paid_amount = view.paid_amount + amount_applied
        self.line_status[line_id] = "matched"
        self.matches_applied.append(
            {"line_id": line_id, "invoice_id": invoice_id, "amount": amount_applied,
             "match_type": match_type}
        )
        return {
            "paid_amount": view.paid_amount, "total": view.total,
            "retention_amount": view.retention_amount,
        }

    async def list_overdue(self, tenant_id: uuid.UUID) -> list[OverdueCandidate]:
        open_states = {
            "SENT", "ACKNOWLEDGED", "CHASING", "PROMISED", "PARTIALLY_PAID", "ESCALATED",
        }
        return [
            OverdueCandidate(
                id=v.id, state=v.state, due_date=v.due_date, total=v.total,
                paid_amount=v.paid_amount, escalation_level=v.escalation_level,
                buyer_id=v.buyer_id,
            )
            for v in self._views.values()
            if v.tenant_id == tenant_id and v.state in open_states
            and v.paid_amount < v.total
        ]

    async def get_tenant_policy(self, tenant_id: uuid.UUID) -> dict[str, Any]:
        for v in self._views.values():
            if v.tenant_id == tenant_id:
                return v.policy
        return {}


__all__ = [
    "BankLineRow",
    "ChaseCandidate",
    "InvoiceRepository",
    "InvoiceView",
    "MemoryInvoiceRepository",
    "OpenInvoiceRow",
    "OverdueCandidate",
    "SqlInvoiceRepository",
]
