"""Reconciler agent (blueprint 5.5).

Thin wrapper over the pure matcher. Kept as an agent for symmetry and so an
optional LLM tie-break (step 3) can be slotted in later without changing the
orchestrator: today, when the deterministic pipeline is unsure, the decision is
returned for human review rather than guessed.
"""

from __future__ import annotations

from app.agents.reconciler import matcher
from app.agents.reconciler.matcher import BankLineInput, MatchDecision, OpenInvoice


class ReconcilerAgent:
    name = "reconciler"

    def match(
        self, line: BankLineInput, candidates: list[OpenInvoice]
    ) -> MatchDecision | None:
        return matcher.match(line, candidates)


__all__ = ["BankLineInput", "MatchDecision", "OpenInvoice", "ReconcilerAgent"]
