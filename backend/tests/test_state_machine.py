"""Invoice state machine (blueprint 4). Pure, no database."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.core.enums import InvoiceState as S
from app.core.events import EventType as E
from app.core.state_machine import TransitionContext, apply


def ctx(**kw) -> TransitionContext:
    base = {"state": S.DRAFT.value, "total": Decimal("1000")}
    base.update(kw)
    return TransitionContext(**base)


def test_validation_pass_goes_to_validated_and_submits() -> None:
    r = apply(ctx(), E.VALIDATOR_PASSED, {"has_errors": False})
    assert r.to_state == S.VALIDATED.value
    assert r.effects[0].event_type == "asp.submit"


def test_validation_with_errors_does_not_pass() -> None:
    r = apply(ctx(), E.VALIDATOR_PASSED, {"has_errors": True})
    assert not r.transitioned and r.reason == "no-matching-transition"


def test_validation_failed_routes_to_doc_collection() -> None:
    r = apply(ctx(), E.VALIDATOR_FAILED)
    assert r.to_state == S.VALIDATION_FAILED.value
    assert r.effects[0].event_type == "doc_collector.run"


def test_asp_accept_moves_to_sent_and_predicts_payment_date() -> None:
    r = apply(ctx(state=S.VALIDATED.value), E.ASP_ACCEPTED)
    assert r.to_state == S.SENT.value
    # Chase scheduling runs via the sweep; the only effect is the prediction.
    assert {e.event_type for e in r.effects} == {"apnavigator.predict"}


def test_paid_invoice_is_not_chased() -> None:
    r = apply(ctx(state=S.SENT.value, paid_amount=Decimal("1000")), E.TIMER_CHASE_DUE)
    assert r.reason == "no-matching-transition"


def test_promise_then_broken_returns_to_chasing() -> None:
    made = apply(ctx(state=S.CHASING.value), E.MESSAGE_INBOUND, {"intent": "promise"})
    assert made.to_state == S.PROMISED.value
    r = apply(ctx(state=S.PROMISED.value), E.TIMER_PROMISE_CHECK)
    assert r.to_state == S.CHASING.value and r.effects[0].payload["level_bump"] == 1


def test_kept_promise_does_not_revert() -> None:
    paid = ctx(state=S.PROMISED.value, paid_amount=Decimal("1000"))
    r = apply(paid, E.TIMER_PROMISE_CHECK)
    assert r.reason == "no-matching-transition"


def test_dispute_from_any_active_and_resolution_returns() -> None:
    r = apply(ctx(state=S.CHASING.value), E.MESSAGE_INBOUND, {"intent": "dispute"})
    assert r.to_state == S.DISPUTED.value
    back = apply(
        ctx(state=S.DISPUTED.value, previous_active_state=S.PARTIALLY_PAID.value),
        E.DISPUTE_RESOLVED,
    )
    assert back.to_state == S.PARTIALLY_PAID.value


def test_full_payment_pays_with_tolerance() -> None:
    r = apply(
        ctx(state=S.SENT.value, total=Decimal("1000"), paid_amount=Decimal("996.00")),
        E.BANK_MATCH_APPLIED,
        {"match_type": "full"},
    )
    assert r.to_state == S.PAID.value


def test_retention_counts_as_paid_in_full() -> None:
    r = apply(
        ctx(
            state=S.ESCALATED.value, total=Decimal("1000"),
            retention_amount=Decimal("100"), paid_amount=Decimal("900"),
        ),
        E.BANK_MATCH_APPLIED,
        {"match_type": "full"},
    )
    assert r.to_state == S.PAID.value


def test_partial_payment() -> None:
    r = apply(
        ctx(state=S.CHASING.value, paid_amount=Decimal("400")),
        E.BANK_MATCH_APPLIED,
        {"match_type": "partial"},
    )
    assert r.to_state == S.PARTIALLY_PAID.value


@pytest.mark.parametrize(
    ("days", "level", "expected"),
    [(8, 0, 1), (25, 1, 2), (50, 2, 3)],
)
def test_overdue_escalation_ladder(days: int, level: int, expected: int) -> None:
    r = apply(
        ctx(state=S.CHASING.value, days_overdue=days, escalation_level=level),
        E.TIMER_OVERDUE_CHECK,
    )
    assert r.to_state == S.ESCALATED.value and r.escalation_level == expected


def test_overdue_does_not_refire_same_level() -> None:
    r = apply(
        ctx(state=S.ESCALATED.value, days_overdue=25, escalation_level=2),
        E.TIMER_OVERDUE_CHECK,
    )
    assert r.reason == "no-matching-transition"


def test_write_off_only_from_escalated() -> None:
    ok = apply(ctx(state=S.ESCALATED.value), E.USER_WRITE_OFF)
    assert ok.to_state == S.WRITTEN_OFF.value
    blocked = apply(ctx(state=S.SENT.value), E.USER_WRITE_OFF)
    assert blocked.reason == "no-matching-transition"
