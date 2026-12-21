"""Simulated Peppol Accredited Service Provider (ASP) gateway (blueprint 8).

Stands in for a real ASP submission. It re-runs the PINT AE rules on the
invoice and rejects anything with an error, and additionally rejects when the
buyer's TIN is not present in a seeded "Peppol directory" (modelling a buyer not
reachable on the network). The interface mirrors what a real ASP SDK call looks
like so it can be swapped in Phase 7.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from app.core.clock import now
from app.rules.pint_ae import rules as pint_rules


@dataclass
class AspResult:
    status: str  # "accepted" | "rejected"
    reasons: list[str] = field(default_factory=list)
    received_at: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reasons": self.reasons,
            "received_at": self.received_at,
        }


class SimulatedAspGateway:
    """In-process ASP. Construct with the set of TINs on the 'network'."""

    def __init__(self, directory: set[str] | None = None, delay_seconds: float = 0.0):
        self.directory = set(directory or set())
        self.delay_seconds = delay_seconds

    async def submit(self, invoice: dict[str, Any]) -> AspResult:
        if self.delay_seconds:
            await asyncio.sleep(self.delay_seconds)
        return self.submit_sync(invoice)

    def submit_sync(self, invoice: dict[str, Any]) -> AspResult:
        reasons: list[str] = []

        errors = [f for f in pint_rules.check(invoice) if f.severity == "error"]
        reasons.extend(f"{f.rule_id}: {f.message}" for f in errors)

        buyer_tin = str((invoice.get("buyer") or {}).get("tin") or "")
        if self.directory and buyer_tin not in self.directory:
            reasons.append(
                "PEPPOL-DIR: buyer is not registered on the Peppol network "
                "(no participant found for this TIN)."
            )

        status = "rejected" if reasons else "accepted"
        return AspResult(status=status, reasons=reasons, received_at=now().isoformat())


__all__ = ["AspResult", "SimulatedAspGateway"]
