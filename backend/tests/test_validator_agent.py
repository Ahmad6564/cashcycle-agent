"""Validator agent end-to-end on synthetic data (blueprint 5.1). No database.

Exercises the two acceptance criteria that do not need Postgres: every planted
defect fails with its rule id / mismatch type, clean invoices pass, and no raw
PII reaches the LLM prompt or the audit sink.
"""

from __future__ import annotations

import json
import uuid

import pytest

from app.agents.base import RecordedLLMClient
from app.agents.validator import ValidatorAgent
from app.core.pii import PiiMasker, assert_clean
from app.core.schemas.agent import AgentContext
from app.seed.generate import build_dataset


class _CollectingAudit:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def log_llm_call(self, **kw) -> None:
        assert_clean(kw["user"])
        assert_clean(kw["system"])
        self.calls.append(kw)


async def _validate(inv: dict, docs: list[dict]) -> dict:
    agent = ValidatorAgent()
    ctx = AgentContext(tenant_id=uuid.uuid4(), invoice=inv, supporting_docs=docs)
    result = await agent.run(ctx)
    return {
        "report": result.facts["validation_result"],
        "event": result.events[0].event_type,
    }


async def test_every_defect_and_mismatch_is_caught_and_clean_passes() -> None:
    data = build_dataset(42)
    pint = mismatch = clean = 0
    for inv in data.invoices:
        gt = data.ground_truth[inv["id"]]
        out = await _validate(inv, data.docs_by_invoice[inv["id"]])
        report, event = out["report"], out["event"]
        rules = {f["rule_id"] for f in report["rule_findings"]}
        types = {m["type"] for m in report["mismatches"]}
        if gt.kind == "pint_defect":
            pint += 1
            assert gt.expected_rule_ids <= rules
            assert event == "validator.failed"
        elif gt.kind == "po_dn_mismatch":
            mismatch += 1
            assert gt.expected_mismatch_types <= types
            assert report["passed"] is False
        else:
            clean += 1
            assert report["passed"] is True and event == "validator.passed"
    assert (pint, mismatch, clean) == (20, 15, 165)


async def test_llm_explanation_path_masks_pii_and_validates_schema() -> None:
    canned = json.dumps(
        {"issues": [{
            "code": "AE-R-012", "severity": "error",
            "plain_english": "VAT does not add up.",
            "plain_arabic": "ضريبة القيمة المضافة غير صحيحة.",
            "suggested_fix": "Recompute VAT at 5%.",
            "fixable_by": "system", "auto_fix": None,
        }]}
    )
    llm = RecordedLLMClient([canned])
    audit = _CollectingAudit()
    inv = {
        "id": str(uuid.uuid4()), "number": "INV-X", "issue_date": "2026-02-01",
        "due_date": "2026-03-03", "currency": "AED", "subtotal": "1000.00",
        "vat_amount": "100.00", "total": "1100.00",  # VAT wrong (should be 50)
        "lines": [{
            "description": "Fit-out for client, contact ahmed@acme.ae", "qty": 10,
            "unit_price": "100", "vat_rate": "5", "tax_category": "S",
            "line_total": "1000.00", "unit": "EA",
        }],
        "supplier": {"name": "Al Noor", "trn": "100123456700003", "tin": "0012345678",
                     "address": {"emirate": "Dubai"}},
        "buyer": {"name": "X LLC", "trn": "100222333444555", "tin": "1112223334"},
    }
    desc = "Fit-out for client, contact ahmed@acme.ae"
    docs = [
        {"type": "po", "data": {"lines": [
            {"description": desc, "qty": 10, "unit_price": "100"}]}},
        {"type": "dn", "data": {"lines": [{"description": desc, "qty": 10}]}},
        {"type": "signoff", "data": {}},
    ]
    ctx = AgentContext(
        tenant_id=uuid.uuid4(), invoice=inv, supporting_docs=docs,
        llm=llm, masker=PiiMasker(["Ahmed"]), audit=audit,
    )
    result = await ValidatorAgent().run(ctx)
    report = result.facts["validation_result"]

    assert {i["code"] for i in report["issues"]} == {"AE-R-012"}
    assert result.events[0].event_type == "validator.failed"
    # The email must never have reached the model.
    _, user_prompt = llm.calls[0]
    assert "ahmed@acme.ae" not in user_prompt
    assert len(audit.calls) == 1


@pytest.mark.parametrize("seed", [1, 42, 99])
async def test_dataset_is_reproducible(seed: int) -> None:
    a = build_dataset(seed)
    b = build_dataset(seed)
    assert [i["number"] for i in a.invoices] == [i["number"] for i in b.invoices]
