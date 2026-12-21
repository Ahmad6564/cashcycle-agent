"""AP-Navigator agent (blueprint 5.3). Pure, no database."""

from __future__ import annotations

import uuid
from decimal import Decimal

from app.agents.ap_navigator import APNavigatorAgent
from app.agents.ap_navigator.agent import NEUTRAL_RELIABILITY
from app.core.schemas.agent import AgentContext


def _ctx(buyer: dict, *, issue="2026-01-01", due="2026-01-31") -> AgentContext:
    return AgentContext(
        tenant_id=uuid.uuid4(),
        invoice={"issue_date": issue, "due_date": due},
        buyer=buyer,
    )


async def test_expected_date_uses_terms_when_no_history() -> None:
    result = await APNavigatorAgent().run(_ctx({"payment_terms_days": 30}))
    # issue + 30d == due, so expected == due
    assert result.facts["expected_payment_date"] == "2026-01-31"
    assert Decimal(result.facts["reliability_score"]) == NEUTRAL_RELIABILITY


async def test_longer_terms_push_expected_date_past_due() -> None:
    result = await APNavigatorAgent().run(_ctx({"payment_terms_days": 60}))
    assert result.facts["expected_payment_date"] == "2026-03-02"  # 2026-01-01 + 60d


async def test_avg_days_to_pay_overrides_terms() -> None:
    buyer = {"payment_terms_days": 30, "ap_profile": {"avg_days_to_pay": 75}}
    result = await APNavigatorAgent().run(_ctx(buyer))
    assert result.facts["expected_payment_date"] == "2026-03-17"  # 2026-01-01 + 75d


async def test_reliability_formula_penalises_disputes_and_broken_promises() -> None:
    buyer = {
        "payment_terms_days": 30,
        "ap_profile": {
            "promise_kept_rate": 0.5, "dispute_rate": 0.2, "avg_days_late": 10,
        },
    }
    result = await APNavigatorAgent().run(_ctx(buyer))
    # 100 - 0.5*10 - 30*(1-0.5) - 20*0.2 = 100 - 5 - 15 - 4 = 76
    assert Decimal(result.facts["reliability_score"]) == Decimal("76.00")


async def test_payment_run_weekday_snaps_expected_date_forward() -> None:
    # 2026-01-31 is a Saturday; snap to the next Monday payment run = 2026-02-02
    buyer = {"payment_terms_days": 30, "ap_profile": {"payment_run": {"weekday": "mon"}}}
    result = await APNavigatorAgent().run(_ctx(buyer))
    assert result.facts["expected_payment_date"] == "2026-02-02"
