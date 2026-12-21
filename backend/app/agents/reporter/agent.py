"""Reporter agent (blueprint 5.7).

Assembles the AR report from the deterministic metrics, then writes a short
narrative. The figures are computed in :mod:`metrics` and passed to the LLM as
fixed inputs; when no LLM is configured a deterministic template narrative is
used instead. The agent never lets the model compute numbers.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from pydantic import BaseModel

from app.agents.base import BaseAgent
from app.agents.reporter import metrics, prompts
from app.agents.reporter.metrics import ReportInvoice
from app.core.schemas.agent import AgentContext


class _Narrative(BaseModel):
    narrative: str


class ReporterAgent(BaseAgent):
    def __init__(self) -> None:
        super().__init__(name="reporter")

    def compute(self, invoices: list[ReportInvoice], today: date) -> dict[str, Any]:
        """Deterministic report body (no LLM, no DB)."""
        return {
            "as_of": today.isoformat(),
            "kpis": metrics.ar_kpis(invoices, today),
            "aging": metrics.aging_buckets(invoices, today),
            "forecast_13w": metrics.cash_forecast(invoices, today),
            "buyers": metrics.buyer_performance(invoices, today),
        }

    async def build(
        self,
        invoices: list[ReportInvoice],
        today: date,
        *,
        tenant_id: uuid.UUID | None = None,
        llm=None,
        masker=None,
        audit=None,
    ) -> dict[str, Any]:
        report = self.compute(invoices, today)
        report["narrative"] = await self._narrative(
            report, tenant_id=tenant_id, llm=llm, masker=masker, audit=audit
        )
        return report

    async def _narrative(
        self, report: dict[str, Any], *, tenant_id, llm, masker, audit
    ) -> str:
        figures = {
            "as_of": report["as_of"],
            "kpis": report["kpis"],
            "aging": report["aging"],
            "forecast_next_4_weeks": report["forecast_13w"][:4],
            "top_buyers_by_outstanding": report["buyers"][:3],
        }
        if llm is None:
            return _template_narrative(report)
        ctx = AgentContext(
            tenant_id=tenant_id or uuid.uuid4(), llm=llm, masker=masker, audit=audit
        )
        try:
            out = await self.llm_structured(
                ctx, system=prompts.SYSTEM, user=prompts.build_user(figures),
                schema=_Narrative, temperature=0.3, max_tokens=400,
                ref_type="report", ref_id=report["as_of"],
            )
            return out.narrative.strip() or _template_narrative(report)
        except Exception:  # narrative is best-effort; figures are the contract
            return _template_narrative(report)

    async def run(self, ctx: AgentContext):  # not used; Reporter works on sets
        raise NotImplementedError("Use ReporterAgent.build with report invoices")


def _template_narrative(report: dict[str, Any]) -> str:
    k = report["kpis"]
    aging = report["aging"]
    next_week = report["forecast_13w"][0] if report["forecast_13w"] else {}
    dso = k.get("dso_days")
    return (
        f"As of {report['as_of']}, outstanding receivables stand at "
        f"AED {k['total_outstanding']}, of which AED {k['overdue_outstanding']} is "
        f"overdue across {k['overdue_invoice_count']} invoice(s). "
        + (f"DSO is {dso} days. " if dso else "")
        + f"Aging over 90 days is AED {aging['90+']}. "
        f"Expected collections next week total about AED "
        f"{next_week.get('weighted', '0')} (reliability-weighted). "
        f"Collection rate to date is {k.get('collection_rate_pct') or 'n/a'}%."
    )


__all__ = ["ReporterAgent"]
