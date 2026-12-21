"""The Validator agent (blueprint 5.1).

Builds the UBL, runs the PINT AE rules and the PO/DN matcher, turns the raw
findings into human-facing issues (via the LLM when available, deterministically
otherwise), assembles a :class:`ValidationReport`, and emits the pass/fail event
the state machine consumes. Pure with respect to the database: it returns an
:class:`AgentResult`; the caller persists ``validation_result`` and the XML.
"""

from __future__ import annotations

from typing import Any

from app.agents.base import BaseAgent
from app.agents.validator import prompts, schematron
from app.agents.validator.matcher import match_invoice_to_docs
from app.agents.validator.ubl_builder import build_ubl
from app.core.events import EventType
from app.core.schemas.agent import AgentContext, AgentResult, StateEventProposal
from app.core.schemas.validation import (
    Mismatch,
    RuleFinding,
    ValidationIssue,
    ValidationReport,
    ValidatorLLMOutput,
)

# Which party can resolve each rule, when the LLM is not used.
_FIXABLE_BY: dict[str, str] = {
    "AE-R-001": "staff", "AE-R-002": "staff", "AE-R-003": "staff",
    "AE-R-004": "system", "AE-R-005": "staff", "AE-R-006": "staff",
    "AE-R-007": "system", "AE-R-008": "staff", "AE-R-009": "staff",
    "AE-R-010": "staff", "AE-R-011": "staff", "AE-R-012": "system",
    "AE-R-013": "system", "AE-R-014": "staff",
}
_MISMATCH_FIXABLE_BY: dict[str, str] = {
    "qty": "staff", "price": "staff", "missing_line": "staff",
    "extra_line": "staff", "no_po": "staff", "no_dn": "staff", "no_signoff": "staff",
}


class ValidatorAgent(BaseAgent):
    def __init__(self) -> None:
        super().__init__(name="validator")

    async def run(self, ctx: AgentContext) -> AgentResult:
        invoice = ctx.invoice
        xml = build_ubl(invoice)
        rule_findings, version = schematron.run(xml, invoice)
        mismatches = match_invoice_to_docs(invoice, ctx.supporting_docs)

        if ctx.llm is not None and (rule_findings or mismatches):
            issues = await self._explain_with_llm(ctx, invoice, rule_findings, mismatches)
        else:
            issues = self._explain_deterministic(rule_findings, mismatches)

        report = ValidationReport(
            passed=not (
                any(f.severity == "error" for f in rule_findings) or bool(mismatches)
            ),
            pint_ae_version=version,
            rule_findings=rule_findings,
            mismatches=mismatches,
            issues=issues,
        )

        event = StateEventProposal(
            event_type=(
                EventType.VALIDATOR_FAILED if report.has_errors
                else EventType.VALIDATOR_PASSED
            ),
            payload={
                "has_errors": report.has_errors,
                "invoice_id": str(invoice.get("id") or ""),
            },
            idempotency_key=f"validate:{invoice.get('id')}:{invoice.get('revision', 0)}",
        )

        return AgentResult(
            events=[event],
            facts={
                "validation_result": report.model_dump(mode="json"),
                "pint_ae_xml": xml,
                "pint_ae_version": version,
            },
            confidence=1.0,
            rationale=(
                f"{len(rule_findings)} rule finding(s), {len(mismatches)} mismatch(es); "
                f"passed={report.passed}"
            ),
        )

    async def _explain_with_llm(
        self,
        ctx: AgentContext,
        invoice: dict[str, Any],
        rule_findings: list[RuleFinding],
        mismatches: list[Mismatch],
    ) -> list[ValidationIssue]:
        summary = {
            "number": invoice.get("number"),
            "currency": invoice.get("currency"),
            "subtotal": str(invoice.get("subtotal")),
            "vat_amount": str(invoice.get("vat_amount")),
            "total": str(invoice.get("total")),
            "line_count": len(invoice.get("lines") or []),
        }
        user = prompts.build_user_prompt(
            summary,
            [f.model_dump() for f in rule_findings],
            [m.model_dump() for m in mismatches],
        )
        out: ValidatorLLMOutput = await self.llm_structured(
            ctx,
            system=prompts.SYSTEM,
            user=user,
            schema=ValidatorLLMOutput,
            temperature=0.0,
            ref_type="invoice",
            ref_id=invoice.get("id"),
        )
        return out.issues

    def _explain_deterministic(
        self, rule_findings: list[RuleFinding], mismatches: list[Mismatch]
    ) -> list[ValidationIssue]:
        """LLM-free explanations, so validation works without an API key."""
        issues: list[ValidationIssue] = []
        for f in rule_findings:
            issues.append(
                ValidationIssue(
                    code=f.rule_id,
                    severity=f.severity,
                    plain_english=f.message,
                    plain_arabic="",  # filled by the LLM path; left blank offline
                    suggested_fix=f"Correct: {f.location or f.rule_id}.",
                    fixable_by=_FIXABLE_BY.get(f.rule_id, "staff"),  # type: ignore[arg-type]
                )
            )
        for m in mismatches:
            issues.append(
                ValidationIssue(
                    code=f"mismatch:{m.type}",
                    severity="error",
                    plain_english=m.detail or f"{m.type} mismatch",
                    plain_arabic="",
                    suggested_fix="Reconcile the invoice with the PO/DN before sending.",
                    fixable_by=_MISMATCH_FIXABLE_BY.get(m.type, "staff"),  # type: ignore[arg-type]
                )
            )
        return issues


__all__ = ["ValidatorAgent"]
