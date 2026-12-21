"""AP-Navigator agent (blueprint 5.3).

Predicts when an invoice will actually be paid and scores how reliable the buyer
is, so the Collector can time and prioritise chasing. The computation is
deterministic: it uses the buyer's contractual terms, any learned ``ap_profile``
statistics, and (when present) a known payment-run day. Richer learning from
payment history arrives with the Reconciler; until then history-derived fields
fall back to neutral defaults, and the agent is structured to use them the
moment they exist.

The agent is pure: it returns facts; the orchestrator persists them.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from app.agents.base import BaseAgent
from app.core.schemas.agent import AgentContext, AgentResult

#: Reliability when nothing is known yet (0-100).
NEUTRAL_RELIABILITY = Decimal("75")

_WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


class APNavigatorAgent(BaseAgent):
    def __init__(self) -> None:
        super().__init__(name="ap_navigator")

    async def run(self, ctx: AgentContext) -> AgentResult:
        invoice = ctx.invoice
        buyer = ctx.buyer or {}
        profile: dict[str, Any] = dict(buyer.get("ap_profile") or {})

        due = _as_date(invoice.get("due_date"))
        issue = _as_date(invoice.get("issue_date"))
        terms = int(buyer.get("payment_terms_days") or 30)
        avg_days = profile.get("avg_days_to_pay")

        expected = self._expected_payment_date(issue, due, terms, avg_days, profile)
        reliability = self._reliability(profile)

        profile["last_updated_by"] = "agent"

        return AgentResult(
            facts={
                "expected_payment_date": expected.isoformat() if expected else None,
                "reliability_score": str(reliability),
                "ap_profile": profile,
            },
            confidence=0.6 if avg_days is None else 0.9,
            rationale=(
                f"expected={expected}, reliability={reliability} "
                f"(terms={terms}d, avg_days_to_pay={avg_days})"
            ),
        )

    def _expected_payment_date(
        self,
        issue: date | None,
        due: date | None,
        terms: int,
        avg_days: Any,
        profile: dict[str, Any],
    ) -> date | None:
        if due is None and issue is None:
            return None
        base_days = int(avg_days) if avg_days is not None else terms
        from_issue = (issue + timedelta(days=base_days)) if issue else due
        expected = max(d for d in (due, from_issue) if d is not None)
        return self._snap_to_payment_run(expected, profile.get("payment_run"))

    @staticmethod
    def _snap_to_payment_run(when: date, payment_run: Any) -> date:
        """Move the date forward to the buyer's next payment-run day, if known."""
        if not payment_run or not isinstance(payment_run, dict):
            return when
        weekday = payment_run.get("weekday")
        if isinstance(weekday, str) and weekday[:3].lower() in _WEEKDAYS:
            target = _WEEKDAYS[weekday[:3].lower()]
            delta = (target - when.weekday()) % 7
            return when + timedelta(days=delta)
        dom = payment_run.get("day_of_month")
        if isinstance(dom, int) and 1 <= dom <= 28:
            if when.day <= dom:
                return when.replace(day=dom)
            month = when.month % 12 + 1
            year = when.year + (1 if when.month == 12 else 0)
            return date(year, month, dom)
        return when

    @staticmethod
    def _reliability(profile: dict[str, Any]) -> Decimal:
        promise_kept = profile.get("promise_kept_rate")
        dispute_rate = profile.get("dispute_rate")
        avg_days_late = profile.get("avg_days_late")
        if promise_kept is None and dispute_rate is None and avg_days_late is None:
            return NEUTRAL_RELIABILITY
        pk = Decimal(str(promise_kept if promise_kept is not None else 1))
        dr = Decimal(str(dispute_rate if dispute_rate is not None else 0))
        late = Decimal(str(avg_days_late if avg_days_late is not None else 0))
        score = (
            Decimal("100")
            - Decimal("0.5") * max(Decimal("0"), late)
            - Decimal("30") * (Decimal("1") - pk)
            - Decimal("20") * dr
        )
        return min(Decimal("100"), max(Decimal("0"), score)).quantize(Decimal("0.01"))


def _as_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


__all__ = ["NEUTRAL_RELIABILITY", "APNavigatorAgent"]
