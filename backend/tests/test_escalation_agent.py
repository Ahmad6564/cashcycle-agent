"""Escalation agent, config and claim pack (blueprint 5.6). Pure, no database."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from app.agents.escalation import EscalationAgent
from app.agents.escalation.claim_pack import WATERMARK, build_claim_pack, choose_forum
from app.agents.escalation.config import OPTION_ACTION, get_escalation_config
from app.core.enums import ActionType, RiskLevel
from app.core.schemas.agent import AgentContext


def _ctx(level: int, reliability: str | None, *, days=48) -> AgentContext:
    return AgentContext(
        tenant_id=uuid.uuid4(),
        invoice={
            "id": str(uuid.uuid4()), "number": "INV-9", "currency": "AED",
            "total": "20000.00", "paid_amount": "0", "issue_date": "2026-01-01",
            "due_date": "2026-01-31", "po_number": "PO-9",
        },
        supplier={"name": "Al Noor"},
        buyer={"name": "Marina Towers", "reliability_score": reliability,
               "contact_email": "ap@b.ae"},
        today=date(2026, 3, 20),
        params={"escalation_level": level, "days_overdue": days,
                "buyer_id": str(uuid.uuid4())},
    )


def test_config_levels_and_options() -> None:
    cfg = get_escalation_config()
    assert cfg.level(1).days_overdue == 7
    assert "small_claims_pack" in cfg.level(2).options
    assert OPTION_ACTION["small_claims_pack"] == ActionType.FILE_CLAIM_DRAFT


def test_choose_forum_uses_difc_under_ceiling() -> None:
    rules = {"DIFC_SCT": {"max_amount_aed": 500000}, "onshore_payment_order": {}}
    assert choose_forum(Decimal("20000"), rules) == "DIFC_SCT"
    assert choose_forum(Decimal("900000"), rules) == "onshore_payment_order"


def test_claim_pack_is_watermarked_draft() -> None:
    pack = build_claim_pack(
        supplier="Al Noor", buyer="Marina Towers", invoice_number="INV-9",
        amount_outstanding=Decimal("20000"), currency="AED", due_date="2026-01-31",
        days_overdue=48, forum="DIFC_SCT", timeline_events=["issued", "due"],
    )
    for doc in pack.documents.values():
        assert WATERMARK in doc
    assert "cover_letter" in pack.documents and "statement_of_claim" in pack.documents


async def test_low_risk_buyer_gets_softest_option() -> None:
    result = await EscalationAgent().run(_ctx(2, "80"))
    brief = result.facts["decision_brief"]
    assert brief["high_risk"] is False
    assert brief["recommended"] == "early_payment_discount"
    action = result.actions[0]
    assert action.type == ActionType.SEND_ESCALATION_OFFER
    assert action.risk_level == RiskLevel.HIGH and action.requires_approval is True


async def test_high_risk_buyer_gets_claim_pack() -> None:
    result = await EscalationAgent().run(_ctx(2, "25"))
    brief = result.facts["decision_brief"]
    assert brief["high_risk"] is True
    assert brief["recommended"] == "small_claims_pack"
    action = result.actions[0]
    assert action.type == ActionType.FILE_CLAIM_DRAFT
    assert action.payload["option"]["forum"] in {"DIFC_SCT", "onshore_payment_order"}
    assert WATERMARK in action.payload["option"]["documents"]["cover_letter"]


async def test_brief_reports_amount_and_level() -> None:
    result = await EscalationAgent().run(_ctx(3, "50"))
    brief = result.facts["decision_brief"]
    assert brief["level"] == 3
    assert brief["amount_outstanding"] == "20000.00"
    assert "INV-9" in brief["summary"]
