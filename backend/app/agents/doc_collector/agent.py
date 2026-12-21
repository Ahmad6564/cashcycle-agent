"""Doc Collector agent (blueprint 5.2).

When validation fails, this agent reads the validator's result and turns the
*staff-fixable* problems — missing PO/DN/sign-off, and field corrections — into
one clear internal request, proposed as a ``send_internal_request`` action.
Policy decides whether it auto-sends (it does by default). Supplying the missing
documents later re-runs validation automatically.
"""

from __future__ import annotations

import uuid
from typing import Any

from app.agents.base import BaseAgent
from app.agents.doc_collector import prompts
from app.core.enums import ActionType
from app.core.schemas.agent import ActionProposal, AgentContext, AgentResult

# Human-readable label for each missing-document mismatch type.
_MISSING_DOC_LABEL = {
    "no_po": "Purchase order (PO)",
    "no_dn": "Delivery note (DN)",
    "no_signoff": "Completion sign-off",
}
_LINE_MISMATCH = {"qty", "price", "missing_line", "extra_line"}


class DocCollectorAgent(BaseAgent):
    def __init__(self) -> None:
        super().__init__(name="doc_collector")

    async def run(self, ctx: AgentContext) -> AgentResult:
        report = ctx.params.get("validation_result") or {}
        needed = self._needed_items(report)
        if not needed:
            needed = ["Review the invoice: it failed validation but no staff-"
                      "fixable items were identified."]

        invoice = ctx.invoice
        number = str(invoice.get("number") or "(no number)")
        supplier = (ctx.supplier or {}).get("name", "Accounts")
        subject, body = prompts.build_request(
            number=number, needed=needed, supplier=supplier
        )

        proposal = ActionProposal(
            type=ActionType.SEND_INTERNAL_REQUEST,
            tenant_id=ctx.tenant_id,
            payload={
                "to": ctx.params.get("owner_email") or "operations@internal",
                "subject": subject,
                "body": body,
                "invoice_number": number,
                "needed": needed,
            },
            rationale=f"Collect {len(needed)} missing item(s) for invoice {number}.",
            invoice_id=_as_uuid(invoice.get("id")),
            buyer_id=_as_uuid(ctx.params.get("buyer_id")),
            proposed_by="agent:doc_collector",
        )
        return AgentResult(
            actions=[proposal],
            facts={"needed": needed},
            rationale=proposal.rationale,
        )

    @staticmethod
    def _needed_items(report: dict[str, Any]) -> list[str]:
        needed: list[str] = []
        seen: set[str] = set()

        for mm in report.get("mismatches", []):
            mtype = mm.get("type")
            if mtype in _MISSING_DOC_LABEL and mtype not in seen:
                needed.append(_MISSING_DOC_LABEL[mtype])
                seen.add(mtype)
            elif mtype in _LINE_MISMATCH:
                ref = mm.get("line_ref") or "a line"
                detail = mm.get("detail") or f"{mtype} mismatch"
                item = f"Reconcile {ref} with the PO/DN: {detail}"
                if item not in needed:
                    needed.append(item)

        for issue in report.get("issues", []):
            if issue.get("fixable_by") == "staff":
                text = issue.get("plain_english") or issue.get("code", "")
                fix = issue.get("suggested_fix")
                item = f"{text} ({fix})" if fix else text
                if item and item not in needed:
                    needed.append(item)
        return needed


def _as_uuid(value: Any) -> uuid.UUID | None:
    if value is None or isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


__all__ = ["DocCollectorAgent"]
