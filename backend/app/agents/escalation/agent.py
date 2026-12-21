"""Escalation agent (blueprint 5.6).

Builds a decision brief for an overdue invoice: the level, the amount at stake,
the buyer's risk, and each allowed option fully drafted (early-payment offer,
financing referral, small-claims pack). It recommends one — the firmest option
for a high-risk buyer, the softest otherwise — and emits that as a single
high-risk action for a human to approve. All drafts are drafts; nothing is sent
or filed until approved.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

from app.agents.base import BaseAgent
from app.agents.escalation import prompts
from app.agents.escalation.claim_pack import build_claim_pack, choose_forum
from app.agents.escalation.config import OPTION_ACTION, get_escalation_config
from app.core.enums import RiskLevel
from app.core.schemas.agent import ActionProposal, AgentContext, AgentResult

# Firmness order, softest → firmest, for choosing the recommendation.
_FIRMNESS = ["early_payment_discount", "financing_referral", "small_claims_pack"]


class EscalationAgent(BaseAgent):
    def __init__(self) -> None:
        super().__init__(name="escalation")

    async def run(self, ctx: AgentContext) -> AgentResult:
        cfg = get_escalation_config()
        level_no = int(ctx.params.get("escalation_level", 1))
        days_overdue = int(ctx.params.get("days_overdue", 0))
        level = cfg.level(level_no)

        invoice = ctx.invoice
        buyer = ctx.buyer or {}
        supplier = (ctx.supplier or {}).get("name", "Accounts")
        currency = invoice.get("currency", "AED")
        outstanding = Decimal(str(invoice.get("total", "0"))) - Decimal(
            str(invoice.get("paid_amount", "0"))
        )
        amount = f"{currency} {outstanding}"
        number = str(invoice.get("number"))

        reliability = _as_decimal(buyer.get("reliability_score"))
        high_risk = (
            reliability is not None
            and reliability < Decimal(str(cfg.high_risk_reliability_below))
        )

        today = ctx.today or _fallback_today()
        options = {
            name: self._build_option(
                name, cfg, number, amount, outstanding, currency, invoice,
                buyer, supplier, days_overdue, today,
            )
            for name in level.options
        }
        recommended = self._recommend(level.options, high_risk=high_risk)

        brief = {
            "level": level_no,
            "days_overdue": days_overdue,
            "amount_outstanding": str(outstanding),
            "currency": currency,
            "buyer": buyer.get("name"),
            "buyer_reliability": str(reliability) if reliability is not None else None,
            "high_risk": high_risk,
            "options": options,
            "recommended": recommended,
            "summary": (
                f"Invoice {number} is {days_overdue} days overdue ({amount}); buyer "
                f"{'is high-risk' if high_risk else 'risk is moderate'}. "
                f"Recommended: {recommended}."
            ),
        }

        proposal = ActionProposal(
            type=OPTION_ACTION[recommended],
            tenant_id=ctx.tenant_id,
            payload={
                "escalation_level": level_no,
                "recommended": recommended,
                "to": buyer.get("contact_email") or "",
                "option": options[recommended],
                "brief": brief,
            },
            rationale=brief["summary"],
            risk_level=RiskLevel.HIGH,
            invoice_id=_as_uuid(invoice.get("id")),
            buyer_id=_as_uuid(ctx.params.get("buyer_id")),
            proposed_by="agent:escalation",
            requires_approval=True,
        )
        return AgentResult(
            actions=[proposal],
            facts={"decision_brief": brief},
            rationale=brief["summary"],
        )

    def _build_option(
        self, name: str, cfg, number: str, amount: str, outstanding: Decimal,
        currency: str, invoice: dict, buyer: dict, supplier: str, days_overdue: int,
        today,
    ) -> dict[str, Any]:
        if name == "early_payment_discount":
            expiry = (today + timedelta(days=cfg.early_payment_validity_days)).isoformat()
            subject, body = prompts.early_payment_offer(
                number=number, amount=amount, discount_pct=cfg.early_payment_max_pct,
                expiry=expiry, supplier=supplier,
            )
            return {"type": name, "subject": subject, "body": body, "expiry": expiry,
                    "discount_pct": cfg.early_payment_max_pct}
        if name == "financing_referral":
            return {
                "type": name,
                "note": prompts.financing_note(
                    number=number, amount=amount, advance_pct=cfg.financing_advance_pct
                ),
            }
        # small_claims_pack
        forum = choose_forum(outstanding, cfg.forum_rules)
        pack = build_claim_pack(
            supplier=supplier, buyer=buyer.get("name", ""), invoice_number=number,
            amount_outstanding=outstanding, currency=currency,
            due_date=invoice.get("due_date", ""), days_overdue=days_overdue,
            forum=forum,
            timeline_events=[
                f"Invoice {number} issued ({invoice.get('issue_date', 'n/a')}).",
                f"Due {invoice.get('due_date', 'n/a')}; now {days_overdue} days overdue.",
                "Reminders sent; no payment received.",
            ],
        )
        return {"type": name, **pack.as_payload()}

    @staticmethod
    def _recommend(options: tuple[str, ...], *, high_risk: bool) -> str:
        ranked = [o for o in _FIRMNESS if o in options]
        if not ranked:
            return options[0]
        return ranked[-1] if high_risk else ranked[0]


def _as_decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (ValueError, TypeError):
        return None


def _as_uuid(value: Any) -> uuid.UUID | None:
    if value is None or isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _fallback_today():
    from app.core.clock import today

    return today()


__all__ = ["EscalationAgent"]
