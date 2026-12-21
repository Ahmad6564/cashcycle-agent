"""The runtime orchestrator (closes the Phase 1 loop).

Subscribes handlers to the event bus so a single published event cascades
through the system exactly as the blueprint's architecture diagram shows:

    invoice.validate_requested
        -> (FSM) stays DRAFT, emits validator.run
        -> ValidatorAgent runs, persists result, emits validator.passed|failed
        -> (FSM) DRAFT -> VALIDATED | VALIDATION_FAILED, emits asp.submit | collect docs
        -> SimulatedAspGateway submits, emits asp.accepted|rejected
        -> (FSM) VALIDATED -> SENT (emits predict + schedule_chase, recorded for Phase 2)

Trigger events drive the deterministic state machine; command/effect events
drive agents and adapters. Effects with no handler yet (chase timers, AP
prediction, doc collection) are simply recorded as events, ready for Phase 2.
The orchestrator holds no lifecycle logic of its own — it delegates every state
decision to :mod:`app.core.state_machine`.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

from app.adapters.asp_gateway import SimulatedAspGateway
from app.adapters.email import EmailAdapter, MemoryEmailAdapter
from app.agents.ap_navigator import APNavigatorAgent
from app.agents.collector import CollectorAgent
from app.agents.collector.cadence import level_at
from app.agents.doc_collector import DocCollectorAgent
from app.agents.escalation import EscalationAgent
from app.agents.reconciler import ReconcilerAgent
from app.agents.reconciler.matcher import BankLineInput, OpenInvoice
from app.agents.validator import ValidatorAgent
from app.core import state_machine
from app.core.clock import now as clock_now
from app.core.clock import today as clock_today
from app.core.enums import (
    ActionType,
    BankLineMatchStatus,
    InvoiceState,
    MessageChannel,
    MessageDirection,
    RiskLevel,
)
from app.core.events import DomainEvent, EventBus, EventType
from app.core.pii import PiiMasker
from app.core.schemas.agent import ActionProposal, AgentContext

#: Lifecycle events the state machine consumes.
TRIGGER_EVENTS: tuple[str, ...] = (
    EventType.INVOICE_VALIDATE_REQUESTED,
    EventType.VALIDATOR_PASSED,
    EventType.VALIDATOR_FAILED,
    EventType.DOCS_COLLECTED,
    EventType.ASP_ACCEPTED,
    EventType.ASP_REJECTED,
    EventType.BUYER_ACK,
    EventType.BUYER_REJECTED,
    EventType.TIMER_CHASE_DUE,
    EventType.MESSAGE_INBOUND,
    EventType.DISPUTE_RESOLVED,
    EventType.BANK_MATCH_APPLIED,
    EventType.TIMER_PROMISE_CHECK,
    EventType.TIMER_OVERDUE_CHECK,
    EventType.USER_WRITE_OFF,
)


def _invoice_id(event: DomainEvent) -> uuid.UUID | None:
    raw = event.payload.get("invoice_id") or event.invoice_id
    if raw is None:
        return None
    return raw if isinstance(raw, uuid.UUID) else uuid.UUID(str(raw))


class Orchestrator:
    """Wires agents, the state machine and adapters onto an event bus."""

    def __init__(
        self,
        bus: EventBus,
        repo,
        *,
        audit=None,
        llm=None,
        asp: SimulatedAspGateway | None = None,
        email: EmailAdapter | None = None,
        today: date | None = None,
        now: datetime | None = None,
    ) -> None:
        self.bus = bus
        self.repo = repo
        self.audit = audit
        self.llm = llm
        self.asp = asp or SimulatedAspGateway()
        self.email = email or MemoryEmailAdapter()
        self.today = today or clock_today()
        self.now = now or clock_now()
        self.validator = ValidatorAgent()
        self.ap_navigator = APNavigatorAgent()
        self.collector = CollectorAgent()
        self.reconciler = ReconcilerAgent()
        self.escalation = EscalationAgent()
        self.doc_collector = DocCollectorAgent()

    def register(self) -> None:
        for event_type in TRIGGER_EVENTS:
            self.bus.register(event_type, self.on_trigger)
        self.bus.register(EventType.VALIDATOR_RUN, self.on_validator_run)
        self.bus.register(EventType.ASP_SUBMIT, self.on_asp_submit)
        self.bus.register(EventType.APNAVIGATOR_PREDICT, self.on_predict)
        self.bus.register(EventType.COLLECTOR_PROPOSE_CHASE, self.on_propose_chase)
        self.bus.register(EventType.ESCALATION_PROPOSE, self.on_escalate)
        self.bus.register(EventType.DOC_COLLECTOR_RUN, self.on_doc_collector_run)
        self.bus.register(
            EventType.VALIDATOR_RERUN_AGAINST_DISPUTE,
            self.on_validator_rerun_against_dispute,
        )

    async def _publish(self, session, event_type: str, view, payload: dict | None = None):
        body = {"invoice_id": str(view.id)}
        if payload:
            body.update(payload)
        await self.bus.publish(
            session,
            DomainEvent(
                type=str(event_type), tenant_id=view.tenant_id, payload=body
            ),
        )

    # --- Trigger events: run the deterministic state machine --------------
    async def on_trigger(self, session, event: DomainEvent) -> None:
        inv_id = _invoice_id(event)
        if inv_id is None:
            return
        view = await self.repo.get_view(inv_id)
        if view is None:
            return

        ctx = view.transition_context(self.today)
        result = state_machine.apply(ctx, event.type, event.payload)

        if result.transitioned:
            previous = view.state
            await self.repo.set_state(view.id, result.to_state, result.escalation_level)
            if self.audit is not None:
                await self.audit.log_state_transition(
                    tenant_id=view.tenant_id,
                    invoice_id=view.id,
                    from_state=previous,
                    to_state=result.to_state,
                    event_type=str(event.type),
                    reason=result.reason,
                )

        for effect in result.effects:
            await self._publish(session, effect.event_type, view, effect.payload)

    # --- Command: run the Validator agent --------------------------------
    async def on_validator_run(self, session, event: DomainEvent) -> None:
        inv_id = _invoice_id(event)
        if inv_id is None:
            return
        view = await self.repo.get_view(inv_id)
        if view is None:
            return

        ctx = AgentContext(
            tenant_id=view.tenant_id,
            invoice=view.canonical(),
            buyer=view.buyer,
            supplier=view.supplier,
            supporting_docs=view.supporting_docs,
            policy=view.policy,
            now=self.now,
            today=self.today,
            llm=self.llm,
            masker=PiiMasker(self._known_names(view)),
            audit=self.audit,
        )
        result = await self.validator.run(ctx)
        await self.repo.save_validation(
            view.id,
            result.facts["validation_result"],
            result.facts["pint_ae_xml"],
            result.facts["pint_ae_version"],
        )
        for proposal in result.events:
            await self._publish(session, proposal.event_type, view, proposal.payload)

    # --- Command: submit to the (simulated) ASP --------------------------
    async def on_asp_submit(self, session, event: DomainEvent) -> None:
        inv_id = _invoice_id(event)
        if inv_id is None:
            return
        view = await self.repo.get_view(inv_id)
        if view is None:
            return

        outcome = self.asp.submit_sync(view.canonical())
        await self.repo.save_asp(
            view.id,
            outcome.status,
            {"reasons": outcome.reasons, "received_at": outcome.received_at},
        )
        next_event = (
            EventType.ASP_ACCEPTED if outcome.status == "accepted"
            else EventType.ASP_REJECTED
        )
        await self._publish(session, next_event, view)

    # --- Command: AP-Navigator prediction (on reaching SENT) -------------
    async def on_predict(self, session, event: DomainEvent) -> None:
        inv_id = _invoice_id(event)
        if inv_id is None:
            return
        view = await self.repo.get_view(inv_id)
        if view is None:
            return
        ctx = AgentContext(
            tenant_id=view.tenant_id,
            invoice=view.canonical(),
            buyer=view.buyer,
            today=self.today,
            now=self.now,
        )
        result = await self.ap_navigator.run(ctx)
        expected = result.facts.get("expected_payment_date")
        await self.repo.save_prediction(
            view.id, date.fromisoformat(expected) if expected else None
        )
        await self.repo.update_buyer(
            view.buyer_id,
            result.facts.get("reliability_score"),
            result.facts.get("ap_profile", {}),
        )

    # --- Command: Collector composes a chase, routed via Approval Gate ---
    async def on_propose_chase(self, session, event: DomainEvent) -> None:
        inv_id = _invoice_id(event)
        if inv_id is None:
            return
        view = await self.repo.get_view(inv_id)
        if view is None:
            return

        level_index = await self.repo.count_actions(
            view.id, ActionType.SEND_CHASE.value
        )
        ctx = AgentContext(
            tenant_id=view.tenant_id,
            invoice=view.canonical(),
            buyer=view.buyer,
            supplier=view.supplier,
            policy=view.policy,
            today=self.today,
            now=self.now,
            llm=self.llm,
            masker=PiiMasker(self._known_names(view)),
            audit=self.audit,
            params={"chase_level_index": level_index, "buyer_id": str(view.buyer_id)},
        )
        result = await self.collector.run(ctx)
        gate = self.build_gate(session)
        reliability = _reliability(view)
        for proposal in result.actions:
            await gate.propose(
                proposal, tenant_policy=view.policy, buyer_reliability=reliability
            )

    def build_gate(self, session):
        """An Approval Gate with the chase and apply-match executors registered."""
        from app.core.approval import ApprovalGate

        gate = ApprovalGate(session, self.audit)
        gate.register_executor(ActionType.SEND_CHASE, self._execute_send_chase)
        gate.register_executor(ActionType.APPLY_MATCH, self._execute_apply_match)
        gate.register_executor(
            ActionType.SEND_INTERNAL_REQUEST, self._execute_internal_request
        )
        for action_type in (
            ActionType.SEND_ESCALATION_OFFER,
            ActionType.SEND_FINANCING_REFERRAL,
            ActionType.FILE_CLAIM_DRAFT,
        ):
            gate.register_executor(action_type, self._execute_escalation)
        return gate

    async def _execute_send_chase(self, session, action) -> dict:
        """Approval-Gate executor: record the outbound message, then send email."""
        from app.core.models import Message

        payload = action.payload or {}
        masker = PiiMasker()
        body = payload.get("body", "")
        message = Message(
            tenant_id=action.tenant_id,
            invoice_id=action.invoice_id,
            buyer_id=action.buyer_id,
            direction=MessageDirection.OUTBOUND.value,
            channel=payload.get("channel", MessageChannel.EMAIL.value),
            language=payload.get("language"),
            subject=payload.get("subject"),
            body=body,
            body_masked=masker.mask(body).text,
            sent_at=self.now,
            action_id=action.id,
        )
        session.add(message)
        await session.flush()
        result = await self.email.send(
            to=payload.get("to", ""),
            subject=payload.get("subject", ""),
            body=body,
        )
        return {"message_id": str(message.id), "delivered": result.delivered}

    # --- Dispute re-validation (blueprint 5.4) ---------------------------
    async def on_validator_rerun_against_dispute(
        self, session, event: DomainEvent
    ) -> None:
        """Re-run the validator for a disputed invoice without moving its state.

        The state machine already moved the invoice to ``DISPUTED``; this
        handler produces a fresh validation snapshot the operator can compare
        against the dispute, and stamps it with ``dispute_review: True`` so the
        UI can label it. It intentionally does NOT emit VALIDATOR_PASSED or
        VALIDATOR_FAILED — those are triggers for the DRAFT→VALIDATED path and
        would reset a dispute mid-review.
        """
        inv_id = _invoice_id(event)
        if inv_id is None:
            return
        view = await self.repo.get_view(inv_id)
        if view is None:
            return
        ctx = AgentContext(
            tenant_id=view.tenant_id, invoice=view.canonical(),
            buyer=view.buyer, supplier=view.supplier,
            supporting_docs=view.supporting_docs, policy=view.policy,
            now=self.now, today=self.today, llm=self.llm,
            masker=PiiMasker(self._known_names(view)), audit=self.audit,
            params={"dispute_review": True},
        )
        result = await self.validator.run(ctx)
        validation = dict(result.facts["validation_result"])
        validation["dispute_review"] = True
        await self.repo.save_validation(
            view.id, validation,
            result.facts["pint_ae_xml"], result.facts["pint_ae_version"],
        )

    # --- Doc collection (blueprint 5.2) ----------------------------------
    async def on_doc_collector_run(self, session, event: DomainEvent) -> None:
        inv_id = _invoice_id(event)
        if inv_id is None:
            return
        view = await self.repo.get_view(inv_id)
        if view is None:
            return
        ctx = AgentContext(
            tenant_id=view.tenant_id,
            invoice=view.canonical(),
            supplier=view.supplier,
            policy=view.policy,
            now=self.now,
            params={
                "validation_result": view.validation_result or {},
                "buyer_id": str(view.buyer_id),
                "owner_email": (view.policy or {}).get("owner_email"),
            },
        )
        result = await self.doc_collector.run(ctx)
        gate = self.build_gate(session)
        for proposal in result.actions:
            await gate.propose(proposal, tenant_policy=view.policy)

    async def _execute_internal_request(self, session, action) -> dict:
        """Approval-Gate executor: record the internal 'missing docs' request."""
        from app.core.models import Message

        payload = action.payload or {}
        masker = PiiMasker()
        body = payload.get("body", "")
        message = Message(
            tenant_id=action.tenant_id, invoice_id=action.invoice_id,
            buyer_id=action.buyer_id, direction=MessageDirection.INTERNAL.value,
            channel=MessageChannel.EMAIL.value, subject=payload.get("subject"),
            body=body, body_masked=masker.mask(body).text, sent_at=self.now,
            action_id=action.id,
        )
        session.add(message)
        await session.flush()
        return {"message_id": str(message.id), "needed": payload.get("needed", [])}

    # --- Escalation (blueprint 5.6) --------------------------------------
    async def on_escalate(self, session, event: DomainEvent) -> None:
        inv_id = _invoice_id(event)
        if inv_id is None:
            return
        view = await self.repo.get_view(inv_id)
        if view is None:
            return

        level = int(event.payload.get("level", view.escalation_level or 1))
        days_overdue = max(0, (self.today - view.due_date).days) if view.due_date else 0
        invoice = {**view.canonical(), "paid_amount": str(view.paid_amount)}
        ctx = AgentContext(
            tenant_id=view.tenant_id,
            invoice=invoice,
            buyer=view.buyer,
            supplier=view.supplier,
            policy=view.policy,
            today=self.today,
            now=self.now,
            llm=self.llm,
            masker=PiiMasker(self._known_names(view)),
            audit=self.audit,
            params={
                "escalation_level": level,
                "days_overdue": days_overdue,
                "buyer_id": str(view.buyer_id),
            },
        )
        result = await self.escalation.run(ctx)
        gate = self.build_gate(session)
        reliability = _reliability(view)
        for proposal in result.actions:
            await gate.propose(
                proposal, tenant_policy=view.policy, buyer_reliability=reliability
            )

    async def _execute_escalation(self, session, action) -> dict:
        """Approval-Gate executor for escalation options (drafts only)."""
        from app.core.models import Message

        payload = action.payload or {}
        option = payload.get("option", {})
        masker = PiiMasker()

        channel = MessageChannel.EMAIL.value
        if action.type == ActionType.SEND_ESCALATION_OFFER.value:
            direction = MessageDirection.OUTBOUND.value
            subject = option.get("subject", "")
            body = option.get("body", "")
            sent = await self.email.send(
                to=payload.get("to", ""), subject=subject, body=body
            )
            delivered = sent.delivered
        else:
            # Financing referral and claim-pack drafts are internal records; the
            # claim pack is never filed here.
            direction = MessageDirection.INTERNAL.value
            subject = f"[{option.get('type', 'escalation')}] invoice escalation draft"
            if action.type == ActionType.FILE_CLAIM_DRAFT.value:
                docs = option.get("documents", {})
                body = (
                    f"{option.get('watermark', 'DRAFT')}\n\n"
                    f"Forum: {option.get('forum', 'n/a')}\n\n"
                    + docs.get("cover_letter", "")
                )
            else:
                body = option.get("note", "")
            delivered = True

        message = Message(
            tenant_id=action.tenant_id, invoice_id=action.invoice_id,
            buyer_id=action.buyer_id, direction=direction, channel=channel,
            subject=subject, body=body, body_masked=masker.mask(body).text,
            sent_at=self.now, action_id=action.id,
        )
        session.add(message)
        await session.flush()
        return {
            "message_id": str(message.id),
            "option": option.get("type"),
            "delivered": delivered,
        }

    async def run_escalation_sweep(self, session, tenant_id: uuid.UUID) -> int:
        """Escalate overdue invoices past their next threshold. Returns count."""
        policy = await self.repo.get_tenant_policy(tenant_id)
        esc = policy.get("escalation", {})
        l1 = int(esc.get("l1_days_overdue", 7))
        l2 = int(esc.get("l2_days_overdue", 21))
        l3 = int(esc.get("l3_days_overdue", 45))
        fired = 0
        for cand in await self.repo.list_overdue(tenant_id):
            if cand.paid_amount >= cand.total or cand.due_date is None:
                continue
            days = max(0, (self.today - cand.due_date).days)
            target = 3 if days >= l3 else 2 if days >= l2 else 1 if days >= l1 else 0
            if target > cand.escalation_level:
                await self.bus.publish(
                    session,
                    DomainEvent(
                        type=EventType.TIMER_OVERDUE_CHECK,
                        tenant_id=tenant_id,
                        payload={"invoice_id": str(cand.id)},
                    ),
                )
                fired += 1
        return fired

    # --- Reconciliation (blueprint 5.5) ----------------------------------
    async def reconcile(
        self, session, tenant_id: uuid.UUID, *, statement_id: uuid.UUID | None = None
    ) -> dict[str, int]:
        """Match unmatched bank lines to open invoices. Returns a summary."""
        summary = {"matched": 0, "review": 0, "unmatched": 0}
        gate = self.build_gate(session)

        for line in await self.repo.list_unmatched_lines(tenant_id, statement_id):
            candidates = [
                OpenInvoice(
                    id=row.id, number=row.number, total=row.total,
                    paid_amount=row.paid_amount, retention_amount=row.retention_amount,
                    buyer_name=row.buyer_name,
                    expected_payment_date=row.expected_payment_date,
                )
                for row in await self.repo.list_open_invoices(tenant_id)
            ]
            decision = self.reconciler.match(
                BankLineInput(
                    id=line.id, amount=line.amount, reference=line.reference,
                    counterparty=line.counterparty, txn_date=line.txn_date,
                    currency=line.currency,
                ),
                candidates,
            )

            if decision is None:
                summary["unmatched"] += 1
                continue
            if decision.match_type == "duplicate":
                await self.repo.set_line_status(
                    line.id, BankLineMatchStatus.NEEDS_REVIEW.value
                )
                summary["review"] += 1
                continue

            proposal = ActionProposal(
                type=ActionType.APPLY_MATCH,
                tenant_id=tenant_id,
                payload={
                    "bank_line_id": str(line.id),
                    "invoice_id": str(decision.invoice_id),
                    "amount_applied": str(decision.amount_applied),
                    "confidence": decision.confidence,
                    "method": decision.method,
                    "match_type": decision.match_type,
                },
                rationale=decision.reason,
                risk_level=RiskLevel.MEDIUM,
                invoice_id=decision.invoice_id,
                proposed_by="agent:reconciler",
                requires_approval=True if decision.needs_review else None,
            )
            action = await gate.propose(proposal, tenant_policy={})
            if action.status == "executed":
                summary["matched"] += 1
            else:
                await self.repo.set_line_status(
                    line.id, BankLineMatchStatus.NEEDS_REVIEW.value
                )
                summary["review"] += 1
        return summary

    async def _execute_apply_match(self, session, action) -> dict:
        """Approval-Gate executor: apply the payment, then drive the FSM."""
        payload = action.payload or {}
        invoice_id = uuid.UUID(payload["invoice_id"])
        result = await self.repo.apply_match(
            uuid.UUID(payload["bank_line_id"]),
            invoice_id,
            Decimal(str(payload["amount_applied"])),
            float(payload["confidence"]),
            str(payload["method"]),
            str(payload["match_type"]),
        )
        paid_in_full = _is_paid_in_full(result)
        await self.bus.publish(
            session,
            DomainEvent(
                type=EventType.BANK_MATCH_APPLIED,
                tenant_id=action.tenant_id,
                payload={
                    "invoice_id": payload["invoice_id"],
                    "match_type": "full" if paid_in_full else "partial",
                },
            ),
        )
        return {
            "invoice_id": payload["invoice_id"],
            "match_type": payload["match_type"],
            "paid_in_full": paid_in_full,
        }

    # --- Chase sweep: publish due chases for a tenant --------------------
    async def run_chase_sweep(self, session, tenant_id: uuid.UUID) -> int:
        """Fire due chases for every eligible invoice. Returns how many fired.

        Skips any invoice whose last chase is still ``proposed`` or
        ``approved`` — repeated sweeps won't flood the Approvals inbox with
        duplicate reminders while a human is still looking at the first.
        """
        today = self.today
        fired = 0
        for cand in await self.repo.list_chaseable(tenant_id):
            if cand.paid_amount >= cand.total:
                continue
            if await self.repo.has_pending_action(
                cand.id, ActionType.SEND_CHASE.value
            ):
                continue  # don't stack another chase on an un-decided one
            index = await self.repo.count_actions(cand.id, ActionType.SEND_CHASE.value)
            level = level_at(index)
            if level is None:  # cadence exhausted
                continue
            due_at = cand.due_date + timedelta(days=level.offset_days_from_due)
            if today < due_at:
                continue
            not_yet_chasing = cand.state in {
                InvoiceState.SENT.value,
                InvoiceState.ACKNOWLEDGED.value,
            }
            event = DomainEvent(
                type=(
                    EventType.TIMER_CHASE_DUE
                    if not_yet_chasing
                    else EventType.COLLECTOR_PROPOSE_CHASE
                ),
                tenant_id=tenant_id,
                payload={"invoice_id": str(cand.id)},
            )
            await self.bus.publish(session, event)
            fired += 1
        return fired

    @staticmethod
    def _known_names(view) -> list[str]:
        approvers = (view.buyer or {}).get("ap_profile", {}).get("approvers") or []
        names = [a.get("name", "") for a in approvers if isinstance(a, dict)]
        return [n for n in names if n]


def _is_paid_in_full(result: dict) -> bool:
    """Mirror the state machine's paid-in-full test on the applied amounts."""
    if not result:
        return False
    total = Decimal(str(result.get("total", "0")))
    paid = Decimal(str(result.get("paid_amount", "0")))
    retention = Decimal(str(result.get("retention_amount", "0")))
    target = total - retention if retention > 0 else total
    tol = max(Decimal("1.00"), (total * Decimal("0.005")).quantize(Decimal("0.01")))
    return paid >= target - tol


def _reliability(view) -> Decimal | None:
    raw = (view.buyer or {}).get("reliability_score")
    if raw is None:
        return None
    try:
        return Decimal(str(raw))
    except (ValueError, TypeError):
        return None


__all__ = ["TRIGGER_EVENTS", "Orchestrator"]
