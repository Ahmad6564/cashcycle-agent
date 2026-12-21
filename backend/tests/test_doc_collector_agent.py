"""Doc Collector agent (blueprint 5.2). Pure, no database.

The agent turns the Validator's result into one deterministic internal
"missing documents" request, proposed as a ``send_internal_request`` action.
"""

from __future__ import annotations

import uuid

from app.agents.doc_collector import DocCollectorAgent
from app.core.enums import ActionType
from app.core.schemas.agent import AgentContext


def _ctx(validation_result: dict) -> AgentContext:
    return AgentContext(
        tenant_id=uuid.uuid4(),
        invoice={"id": str(uuid.uuid4()), "number": "INV-77", "currency": "AED"},
        supplier={"name": "Al Noor Trading"},
        params={
            "validation_result": validation_result,
            "buyer_id": str(uuid.uuid4()),
            "owner_email": "ops@alnoor.ae",
        },
    )


async def test_missing_docs_become_labelled_items() -> None:
    result = await DocCollectorAgent().run(
        _ctx({"mismatches": [{"type": "no_po"}, {"type": "no_dn"},
                             {"type": "no_signoff"}]})
    )
    (proposal,) = result.actions
    assert proposal.type == ActionType.SEND_INTERNAL_REQUEST
    needed = proposal.payload["needed"]
    assert needed == [
        "Purchase order (PO)",
        "Delivery note (DN)",
        "Completion sign-off",
    ]
    assert proposal.proposed_by == "agent:doc_collector"
    assert proposal.payload["to"] == "ops@alnoor.ae"


async def test_duplicate_mismatch_types_are_deduped() -> None:
    result = await DocCollectorAgent().run(
        _ctx({"mismatches": [{"type": "no_po"}, {"type": "no_po"}]})
    )
    assert result.actions[0].payload["needed"] == ["Purchase order (PO)"]


async def test_line_mismatch_and_staff_issue_are_included() -> None:
    report = {
        "mismatches": [
            {"type": "qty", "line_ref": "Line 2",
             "detail": "invoice 10 vs DN 8"},
        ],
        "issues": [
            {"code": "MISSING_TRN", "plain_english": "Buyer TRN is missing",
             "suggested_fix": "Add the buyer tax number", "fixable_by": "staff"},
            {"code": "ASP_DOWN", "plain_english": "ASP unreachable",
             "fixable_by": "system"},
        ],
    }
    needed = (await DocCollectorAgent().run(_ctx(report))).actions[0].payload["needed"]
    assert needed == [
        "Reconcile Line 2 with the PO/DN: invoice 10 vs DN 8",
        "Buyer TRN is missing (Add the buyer tax number)",
    ]
    # system-fixable issues are never asked of staff
    assert all("ASP unreachable" not in item for item in needed)


async def test_empty_report_falls_back_to_review_note() -> None:
    needed = (await DocCollectorAgent().run(_ctx({}))).actions[0].payload["needed"]
    assert len(needed) == 1
    assert "failed validation" in needed[0]
