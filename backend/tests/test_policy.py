"""Approval policy (blueprint 6). Pure, no database."""

from __future__ import annotations

from app.core.enums import ActionType, RiskLevel
from app.core.policy import decide

POLICY = {
    "auto_send_internal_requests": True,
    "auto_send_chase_levels": ["L0"],
}


def test_internal_request_auto_sends_when_enabled() -> None:
    d = decide(ActionType.SEND_INTERNAL_REQUEST, policy=POLICY)
    assert d.requires_approval is False


def test_internal_request_needs_approval_when_disabled() -> None:
    d = decide(
        ActionType.SEND_INTERNAL_REQUEST,
        policy={"auto_send_internal_requests": False},
    )
    assert d.requires_approval is True


def _chase(level: str):
    return decide(ActionType.SEND_CHASE, policy=POLICY, payload={"level": level})


def test_chase_level_allowlist() -> None:
    assert _chase("L0").requires_approval is False
    assert _chase("L2").requires_approval is True


def test_apply_match_auto_only_when_confident_and_safe_type() -> None:
    safe = decide(
        ActionType.APPLY_MATCH, policy=POLICY,
        payload={"confidence": 0.95, "match_type": "full"},
    )
    risky = decide(
        ActionType.APPLY_MATCH, policy=POLICY,
        payload={"confidence": 0.8, "match_type": "partial"},
    )
    assert safe.requires_approval is False and risky.requires_approval is True


def test_escalation_always_needs_approval() -> None:
    assert decide(ActionType.FILE_CLAIM_DRAFT, policy=POLICY).requires_approval is True
    offer = decide(ActionType.SEND_ESCALATION_OFFER, policy=POLICY)
    assert offer.requires_approval is True


def test_low_reliability_buyer_forces_high_risk_review() -> None:
    d = decide(
        ActionType.SEND_CHASE, policy=POLICY,
        payload={"level": "L0"}, buyer_reliability=30,
    )
    assert d.requires_approval is True and d.risk_level == RiskLevel.HIGH
