"""Collector agent (blueprint 5.4).

Composes the chase message for the current cadence level and returns a
``send_chase`` action proposal. It never sends anything itself — the
orchestrator routes the proposal through the Approval Gate, which decides
whether a human must approve before it goes out.

Works with no LLM (deterministic templates); when a client is present it may
polish tone within hard constraints, always falling back to the template.
"""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel

from app.agents.base import BaseAgent
from app.agents.collector import prompts
from app.agents.collector.cadence import ChaseLevel, get_cadence, level_at
from app.core.enums import ActionType
from app.core.schemas.agent import ActionProposal, AgentContext, AgentResult


class _Polished(BaseModel):
    subject: str
    body: str


class CollectorAgent(BaseAgent):
    def __init__(self) -> None:
        super().__init__(name="collector")

    async def run(self, ctx: AgentContext) -> AgentResult:
        level_index = int(ctx.params.get("chase_level_index", 0))
        level = level_at(level_index) or get_cadence()[-1]

        invoice = ctx.invoice
        buyer = ctx.buyer or {}
        supplier = (ctx.supplier or {}).get("name", "Accounts")
        language = (buyer.get("preferred_language") or "en").lower()
        amount = f"{invoice.get('currency', 'AED')} {invoice.get('total')}"
        number = str(invoice.get("number"))

        subject = prompts.build_subject(number, amount, invoice.get("due_date", ""))
        body = prompts.build_body(
            language=language,
            tone=level.tone,
            number=number,
            amount=amount,
            po=invoice.get("po_number") or "",
            due_date=invoice.get("due_date", ""),
            supplier=supplier,
        )
        if ctx.llm is not None:
            subject, body = await self._polish(ctx, subject, body)

        proposal = ActionProposal(
            type=ActionType.SEND_CHASE,
            tenant_id=ctx.tenant_id,
            payload={
                "level": level.name,
                "tone": level.tone,
                "channel": level.channel,
                "cc_approver": level.cc_approver,
                "language": language,
                "to": buyer.get("contact_email") or "",
                "subject": subject,
                "body": body,
                "invoice_number": number,
            },
            rationale=f"Chase {level.name} ({level.tone}) for invoice {number}.",
            risk_level=level.risk,
            invoice_id=_as_uuid(invoice.get("id")),
            buyer_id=_as_uuid(ctx.params.get("buyer_id")),
            proposed_by="agent:collector",
        )
        return AgentResult(
            actions=[proposal],
            facts={"level": level.name, "level_index": level_index},
            rationale=proposal.rationale,
        )

    async def _polish(
        self, ctx: AgentContext, subject: str, body: str
    ) -> tuple[str, str]:
        try:
            out = await self.llm_structured(
                ctx,
                system=prompts.POLISH_SYSTEM,
                user=f"Subject: {subject}\n\nBody:\n{body}",
                schema=_Polished,
                temperature=0.4,
                max_tokens=400,
            )
            return out.subject or subject, out.body or body
        except Exception:  # polish is best-effort; template is the contract
            return subject, body


def _as_uuid(value: Any) -> uuid.UUID | None:
    if value is None or isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def chase_level_for_index(index: int) -> ChaseLevel:
    return level_at(index) or get_cadence()[-1]


__all__ = ["CollectorAgent", "chase_level_for_index"]
