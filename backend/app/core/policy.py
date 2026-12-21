"""Approval policy (blueprint 6).

Pure functions that decide whether a proposed action may execute without a
human, and at what risk level. The Approval Gate (:mod:`app.core.approval`)
calls :func:`decide` for every action; nothing here touches the database.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.core.enums import ActionType, RiskLevel

#: Below this reliability score a buyer-facing action is forced to human review.
LOW_RELIABILITY_THRESHOLD = Decimal("40")

#: Confidence/type at which a reconciliation match may auto-apply.
AUTO_MATCH_MIN_CONFIDENCE = 0.9
AUTO_MATCH_TYPES = frozenset({"full", "retention"})

#: Actions that result in a message or filing reaching the buyer.
BUYER_FACING_ACTIONS = frozenset(
    {
        ActionType.SEND_CHASE,
        ActionType.SEND_ESCALATION_OFFER,
        ActionType.FILE_CLAIM_DRAFT,
        ActionType.RESEND_INVOICE,
    }
)


class Decision:
    """Result of :func:`decide`."""

    __slots__ = ("requires_approval", "risk_level")

    def __init__(self, requires_approval: bool, risk_level: RiskLevel) -> None:
        self.requires_approval = requires_approval
        self.risk_level = risk_level

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return (
            f"Decision(requires_approval={self.requires_approval}, "
            f"risk_level={self.risk_level})"
        )

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Decision)
            and other.requires_approval == self.requires_approval
            and other.risk_level == self.risk_level
        )


def _base_requires_approval(
    action_type: ActionType, policy: dict[str, Any], payload: dict[str, Any]
) -> bool:
    if action_type == ActionType.SEND_INTERNAL_REQUEST:
        return not bool(policy.get("auto_send_internal_requests", True))
    if action_type == ActionType.SEND_CHASE:
        level = str(payload.get("level", ""))
        return level not in set(policy.get("auto_send_chase_levels", []))
    if action_type == ActionType.UPDATE_AP_PROFILE:
        # Low-risk learning; auto-applied unless it contradicts a user value.
        return bool(payload.get("contradicts_user_value", False))
    if action_type == ActionType.APPLY_MATCH:
        confidence = float(payload.get("confidence", 0.0))
        match_type = str(payload.get("match_type", ""))
        auto = confidence >= AUTO_MATCH_MIN_CONFIDENCE and match_type in AUTO_MATCH_TYPES
        return not auto
    # Escalation offers, financing referrals, claim drafts: always reviewed.
    return True


def decide(
    action_type: ActionType,
    *,
    policy: dict[str, Any],
    risk_level: RiskLevel = RiskLevel.MEDIUM,
    buyer_reliability: Decimal | float | None = None,
    payload: dict[str, Any] | None = None,
) -> Decision:
    """Compute ``(requires_approval, effective_risk)`` for an action."""
    payload = payload or {}
    requires = _base_requires_approval(action_type, policy, payload)
    effective_risk = risk_level

    buyer_facing = buyer_reliability is not None and action_type in BUYER_FACING_ACTIONS
    if buyer_facing and Decimal(str(buyer_reliability)) < LOW_RELIABILITY_THRESHOLD:
        requires = True
        effective_risk = RiskLevel.HIGH

    return Decision(requires_approval=requires, risk_level=effective_risk)


__all__ = [
    "AUTO_MATCH_MIN_CONFIDENCE",
    "AUTO_MATCH_TYPES",
    "BUYER_FACING_ACTIONS",
    "LOW_RELIABILITY_THRESHOLD",
    "Decision",
    "decide",
]
