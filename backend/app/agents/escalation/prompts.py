"""Escalation option drafts (blueprint 5.6).

Deterministic templates for the buyer-facing early-payment offer and the
internal financing note. Facts come from the decision brief; an LLM may later
polish tone without changing numbers.
"""

from __future__ import annotations

PROMPT_VERSION = "1.0"


def early_payment_offer(
    *, number: str, amount: str, discount_pct: float, expiry: str, supplier: str
) -> tuple[str, str]:
    subject = f"Invoice {number}: {discount_pct:g}% early-settlement offer"
    body = (
        f"Invoice {number} ({amount}) is now overdue. To help close it out, we can "
        f"apply a {discount_pct:g}% early-settlement discount if payment reaches us by "
        f"{expiry}. Let us know and we'll send an updated statement.\n\n"
        f"Kind regards,\n{supplier} Accounts"
    )
    return subject, body


def financing_note(*, number: str, amount: str, advance_pct: float) -> str:
    return (
        f"Internal note: invoice {number} ({amount}) is a candidate for invoice "
        f"financing (est. advance ~{advance_pct:g}% of face value) to bridge the "
        f"cash gap while collection continues. Review with finance before acting."
    )


__all__ = ["PROMPT_VERSION", "early_payment_offer", "financing_note"]
