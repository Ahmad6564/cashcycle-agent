"""The invoice lifecycle state machine (blueprint 4, hard rule 1).

This module is the *single authority* on legal invoice transitions. It is pure:
it takes a :class:`TransitionContext` snapshot plus an event and returns a
:class:`TransitionResult` describing the new state and the follow-up events to
emit. It never calls an LLM, never touches the database, and never mutates its
inputs. The caller (worker/orchestrator) persists the new state, writes the
audit row and publishes the emitted effects.

Representing the table as data (a list of :class:`Transition`) keeps it
auditable and lets ``tests/test_state_machine.py`` assert every row.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal

from app.core.enums import ACTIVE_INVOICE_STATES, InvoiceState
from app.core.events import EventType

# --- Context & result ----------------------------------------------------


@dataclass
class TransitionContext:
    """Immutable snapshot of the fields guards need to decide a transition."""

    state: str
    total: Decimal = Decimal("0")
    paid_amount: Decimal = Decimal("0")
    retention_amount: Decimal = Decimal("0")
    escalation_level: int = 0
    days_overdue: int = 0
    is_disputed: bool = False
    previous_active_state: str | None = None
    # Escalation thresholds, from tenants.policy["escalation"].
    l1_days: int = 7
    l2_days: int = 21
    l3_days: int = 45

    def tolerance(self) -> Decimal:
        """Paid-in-full tolerance: max(1.00 AED, 0.5% of total)."""
        half_pct = (self.total * Decimal("0.005")).quantize(Decimal("0.01"))
        return max(Decimal("1.00"), half_pct)

    def paid_in_full(self) -> bool:
        target = self.total
        if self.retention_amount > 0:
            target = self.total - self.retention_amount
        return self.paid_amount >= target - self.tolerance()

    def target_escalation_level(self) -> int:
        if self.days_overdue >= self.l3_days:
            return 3
        if self.days_overdue >= self.l2_days:
            return 2
        if self.days_overdue >= self.l1_days:
            return 1
        return 0


@dataclass
class Effect:
    """A follow-up event the transition asks the caller to publish."""

    event_type: str
    payload: dict = field(default_factory=dict)


@dataclass
class TransitionResult:
    transitioned: bool
    to_state: str | None
    effects: list[Effect] = field(default_factory=list)
    reason: str = ""
    # Set when the transition changes the escalation level.
    escalation_level: int | None = None


Guard = Callable[[TransitionContext, dict], bool]
ToState = Callable[[TransitionContext, dict], str | None]
Effects = Callable[[TransitionContext, dict], list[Effect]]


@dataclass
class Transition:
    event: str
    to: str | ToState | None
    from_states: frozenset[str] | None = None  # None → any active state
    guard: Guard | None = None
    effects: Effects | None = None
    name: str = ""

    def matches(self, ctx: TransitionContext, payload: dict) -> bool:
        states = (
            self.from_states if self.from_states is not None else ACTIVE_INVOICE_STATES
        )
        if ctx.state not in states:
            return False
        return self.guard is None or self.guard(ctx, payload)


# --- Guards --------------------------------------------------------------


def _no_error_findings(ctx: TransitionContext, payload: dict) -> bool:
    return not payload.get("has_errors", False)


def _has_error_findings(ctx: TransitionContext, payload: dict) -> bool:
    return bool(payload.get("has_errors", False))


def _not_paid_not_disputed(ctx: TransitionContext, payload: dict) -> bool:
    return not ctx.paid_in_full() and not ctx.is_disputed


def _intent_is(intent: str) -> Guard:
    def guard(ctx: TransitionContext, payload: dict) -> bool:
        return payload.get("intent") == intent

    return guard


def _match_full(ctx: TransitionContext, payload: dict) -> bool:
    return payload.get("match_type") == "full" and ctx.paid_in_full()


def _match_partial(ctx: TransitionContext, payload: dict) -> bool:
    return payload.get("match_type") in {"partial", "short"} and not ctx.paid_in_full()


def _not_paid(ctx: TransitionContext, payload: dict) -> bool:
    return not ctx.paid_in_full()


def _overdue_advances(ctx: TransitionContext, payload: dict) -> bool:
    return (
        not ctx.paid_in_full()
        and ctx.target_escalation_level() > ctx.escalation_level
    )


# --- Effect builders -----------------------------------------------------


def _fx(event_type: str, **payload) -> list[Effect]:
    return [Effect(event_type=str(event_type), payload=payload)]


def _effects_validated(ctx: TransitionContext, payload: dict) -> list[Effect]:
    return _fx(EventType.ASP_SUBMIT)


def _effects_accepted(ctx: TransitionContext, payload: dict) -> list[Effect]:
    # Chase scheduling is driven by the sweep (:meth:`Orchestrator.run_chase_sweep`)
    # reading persisted state — no separate timer effect needed.
    return [Effect(EventType.APNAVIGATOR_PREDICT, {})]


def _effects_promise_broken(ctx: TransitionContext, payload: dict) -> list[Effect]:
    return _fx(EventType.COLLECTOR_PROPOSE_CHASE, level_bump=1)


def _effects_partial(ctx: TransitionContext, payload: dict) -> list[Effect]:
    # Remainder chasing is handled by the sweep too; no scheduler bridge exists.
    return []


def _effects_escalate(ctx: TransitionContext, payload: dict) -> list[Effect]:
    return _fx(EventType.ESCALATION_PROPOSE, level=ctx.target_escalation_level())


def _dispute_return_state(ctx: TransitionContext, payload: dict) -> str:
    return ctx.previous_active_state or InvoiceState.CHASING.value


# --- The table -----------------------------------------------------------

S = InvoiceState

TRANSITIONS: list[Transition] = [
    Transition(
        name="request-validation",
        from_states=frozenset({S.DRAFT}),
        event=EventType.INVOICE_VALIDATE_REQUESTED,
        to=None,
        effects=lambda c, p: _fx(EventType.VALIDATOR_RUN),
    ),
    Transition(
        name="validation-passed",
        from_states=frozenset({S.DRAFT}),
        event=EventType.VALIDATOR_PASSED,
        guard=_no_error_findings,
        to=S.VALIDATED.value,
        effects=_effects_validated,
    ),
    Transition(
        name="validation-failed",
        from_states=frozenset({S.DRAFT}),
        event=EventType.VALIDATOR_FAILED,
        to=S.VALIDATION_FAILED.value,
        effects=lambda c, p: _fx(EventType.DOC_COLLECTOR_RUN),
    ),
    Transition(
        name="docs-collected-revalidate",
        from_states=frozenset({S.VALIDATION_FAILED, S.REJECTED_BY_BUYER}),
        event=EventType.DOCS_COLLECTED,
        to=S.DRAFT.value,
        effects=lambda c, p: _fx(EventType.INVOICE_VALIDATE_REQUESTED),
    ),
    Transition(
        name="asp-accepted",
        from_states=frozenset({S.VALIDATED}),
        event=EventType.ASP_ACCEPTED,
        to=S.SENT.value,
        effects=_effects_accepted,
    ),
    Transition(
        name="asp-rejected",
        from_states=frozenset({S.VALIDATED}),
        event=EventType.ASP_REJECTED,
        to=S.VALIDATION_FAILED.value,
        effects=lambda c, p: _fx(EventType.DOC_COLLECTOR_RUN),
    ),
    Transition(
        name="buyer-ack",
        from_states=frozenset({S.SENT}),
        event=EventType.BUYER_ACK,
        to=S.ACKNOWLEDGED.value,
    ),
    Transition(
        name="buyer-rejected",
        from_states=frozenset({S.SENT, S.ACKNOWLEDGED, S.CHASING}),
        event=EventType.BUYER_REJECTED,
        to=S.REJECTED_BY_BUYER.value,
        effects=lambda c, p: _fx(EventType.DOC_COLLECTOR_RUN),
    ),
    Transition(
        name="chase-due",
        from_states=frozenset({S.SENT, S.ACKNOWLEDGED}),
        event=EventType.TIMER_CHASE_DUE,
        guard=_not_paid_not_disputed,
        to=S.CHASING.value,
        effects=lambda c, p: _fx(EventType.COLLECTOR_PROPOSE_CHASE),
    ),
    Transition(
        name="promise-made",
        from_states=frozenset({S.CHASING, S.SENT, S.ACKNOWLEDGED}),
        event=EventType.MESSAGE_INBOUND,
        guard=_intent_is("promise"),
        to=S.PROMISED.value,
        # TIMER_PROMISE_CHECK must be *scheduled* for the promised date by a
        # timer bridge, not emitted synchronously — otherwise the in-band
        # cascade immediately re-fires it and flips PROMISED → CHASING.
    ),
    Transition(
        name="promise-broken",
        from_states=frozenset({S.PROMISED}),
        event=EventType.TIMER_PROMISE_CHECK,
        guard=_not_paid,
        to=S.CHASING.value,
        effects=_effects_promise_broken,
    ),
    Transition(
        name="dispute-raised",
        from_states=None,  # any active state
        event=EventType.MESSAGE_INBOUND,
        guard=_intent_is("dispute"),
        to=S.DISPUTED.value,
        effects=lambda c, p: _fx(EventType.VALIDATOR_RERUN_AGAINST_DISPUTE),
    ),
    Transition(
        name="dispute-resolved",
        from_states=frozenset({S.DISPUTED}),
        event=EventType.DISPUTE_RESOLVED,
        to=_dispute_return_state,
        effects=lambda c, p: _fx(EventType.COLLECTOR_PROPOSE_CHASE, level="L0")
        if p.get("resend")
        else [],
    ),
    Transition(
        name="paid-in-full",
        from_states=None,
        event=EventType.BANK_MATCH_APPLIED,
        guard=_match_full,
        to=S.PAID.value,
    ),
    Transition(
        name="partially-paid",
        from_states=None,
        event=EventType.BANK_MATCH_APPLIED,
        guard=_match_partial,
        to=S.PARTIALLY_PAID.value,
        effects=_effects_partial,
    ),
    Transition(
        name="overdue-escalate",
        from_states=None,
        event=EventType.TIMER_OVERDUE_CHECK,
        guard=_overdue_advances,
        to=S.ESCALATED.value,
        effects=_effects_escalate,
    ),
    Transition(
        name="write-off",
        from_states=frozenset({S.ESCALATED}),
        event=EventType.USER_WRITE_OFF,
        to=S.WRITTEN_OFF.value,
    ),
]


def _resolve_to(
    transition: Transition, ctx: TransitionContext, payload: dict
) -> str | None:
    if callable(transition.to):
        return transition.to(ctx, payload)
    return transition.to


def apply(
    ctx: TransitionContext, event_type: str, payload: dict | None = None
) -> TransitionResult:
    """Apply ``event_type`` to ``ctx``; return the resulting transition.

    The first matching row (in table order) wins. An effect-only row (``to`` is
    ``None``) returns ``transitioned=False`` but still carries effects.
    """
    payload = payload or {}
    for transition in TRANSITIONS:
        if transition.event != str(event_type):
            continue
        if not transition.matches(ctx, payload):
            continue

        to_state = _resolve_to(transition, ctx, payload)
        effects = transition.effects(ctx, payload) if transition.effects else []
        new_level: int | None = None
        if to_state == S.ESCALATED.value:
            new_level = ctx.target_escalation_level()
        changed = to_state is not None and to_state != ctx.state
        return TransitionResult(
            transitioned=changed,
            to_state=to_state if to_state is not None else ctx.state,
            effects=effects,
            reason=transition.name,
            escalation_level=new_level,
        )

    return TransitionResult(
        transitioned=False,
        to_state=ctx.state,
        effects=[],
        reason="no-matching-transition",
    )


__all__ = [
    "TRANSITIONS",
    "Effect",
    "Transition",
    "TransitionContext",
    "TransitionResult",
    "apply",
]
