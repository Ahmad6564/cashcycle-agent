"""Collector agent + cadence (blueprint 5.4). Pure, no database."""

from __future__ import annotations

import uuid

from app.agents.collector import CollectorAgent
from app.agents.collector.cadence import get_cadence, level_at
from app.core.enums import ActionType, RiskLevel
from app.core.schemas.agent import AgentContext


def _ctx(level_index: int, *, language: str = "en") -> AgentContext:
    return AgentContext(
        tenant_id=uuid.uuid4(),
        invoice={
            "id": str(uuid.uuid4()), "number": "INV-2026-1000", "currency": "AED",
            "total": "5250.00", "due_date": "2026-02-01", "po_number": "PO-1000",
        },
        buyer={"contact_email": "ap@buyer.example", "preferred_language": language},
        supplier={"name": "Al Noor Interiors"},
        params={"chase_level_index": level_index, "buyer_id": str(uuid.uuid4())},
    )


def test_cadence_has_four_ordered_levels() -> None:
    names = [level.name for level in get_cadence()]
    assert names == ["L0", "L1", "L2", "L3"]
    assert level_at(99) is None


async def test_collector_builds_send_chase_action_for_level() -> None:
    result = await CollectorAgent().run(_ctx(0))
    assert len(result.actions) == 1
    action = result.actions[0]
    assert action.type == ActionType.SEND_CHASE
    assert action.payload["level"] == "L0"
    assert action.risk_level == RiskLevel.LOW
    assert "INV-2026-1000" in action.payload["subject"]
    assert "AED 5250.00" in action.payload["body"]
    assert action.payload["to"] == "ap@buyer.example"


async def test_higher_level_raises_risk_and_cc_approver() -> None:
    action = (await CollectorAgent().run(_ctx(2))).actions[0]  # L2
    assert action.payload["level"] == "L2"
    assert action.risk_level == RiskLevel.MEDIUM
    assert action.payload["cc_approver"] is True


async def test_arabic_buyer_gets_arabic_body() -> None:
    action = (await CollectorAgent().run(_ctx(0, language="ar"))).actions[0]
    assert action.payload["language"] == "ar"
    # Arabic reminder contains the invoice number and some Arabic text
    assert "INV-2026-1000" in action.payload["body"]
    assert any("؀" <= ch <= "ۿ" for ch in action.payload["body"])
