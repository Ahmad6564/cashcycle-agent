"""Small-claims pack draft builder (blueprint 5.6).

Produces the text of a claim pack — cover letter, statement of claim, and an
evidence timeline — as **drafts only**, every document watermarked so it can
never be mistaken for a filed instrument (hard rule in blueprint 5.6/15). No
court or authority is ever contacted; a human files, after counsel.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

WATERMARK = "DRAFT — review with counsel before filing. Not a filed document."


@dataclass
class ClaimPack:
    forum: str
    documents: dict[str, str]

    def as_payload(self) -> dict[str, Any]:
        return {"forum": self.forum, "watermark": WATERMARK, "documents": self.documents}


def choose_forum(amount: Decimal, forum_rules: dict[str, dict]) -> str:
    """Pick an advisory forum; DIFC SCT has an amount ceiling."""
    difc = forum_rules.get("DIFC_SCT", {})
    ceiling = difc.get("max_amount_aed")
    if ceiling is not None and amount <= Decimal(str(ceiling)):
        return "DIFC_SCT"
    return "onshore_payment_order"


def build_claim_pack(
    *,
    supplier: str,
    buyer: str,
    invoice_number: str,
    amount_outstanding: Decimal,
    currency: str,
    due_date: str,
    days_overdue: int,
    forum: str,
    timeline_events: list[str],
) -> ClaimPack:
    amount = f"{currency} {amount_outstanding}"
    cover_letter = (
        f"[{WATERMARK}]\n\n"
        f"From: {supplier}\nTo: {buyer}\n\n"
        f"Re: Overdue invoice {invoice_number} — {amount}\n\n"
        f"Invoice {invoice_number} for {amount} fell due on {due_date} and remains "
        f"unpaid {days_overdue} days later. Despite reminders, payment has not been "
        f"received. We intend to pursue recovery through {_forum_label(forum)} unless "
        f"the outstanding amount is settled. This letter is a draft for internal "
        f"review."
    )
    statement_of_claim = (
        f"[{WATERMARK}]\n\n"
        f"STATEMENT OF CLAIM (DRAFT)\n"
        f"Claimant: {supplier}\nRespondent: {buyer}\n"
        f"Forum: {_forum_label(forum)}\n\n"
        f"1. The Claimant supplied goods/services invoiced under {invoice_number}.\n"
        f"2. The agreed sum of {amount} became due on {due_date}.\n"
        f"3. The Respondent has failed to pay; the sum is {days_overdue} days overdue.\n"
        f"4. The Claimant seeks the outstanding {amount} plus any recoverable costs.\n"
    )
    timeline = (
        f"[{WATERMARK}]\n\nEVIDENCE TIMELINE (DRAFT)\n"
        + "\n".join(f"- {event}" for event in timeline_events)
    )
    return ClaimPack(
        forum=forum,
        documents={
            "cover_letter": cover_letter,
            "statement_of_claim": statement_of_claim,
            "timeline": timeline,
        },
    )


def _forum_label(forum: str) -> str:
    return {
        "DIFC_SCT": "the DIFC Courts Small Claims Tribunal",
        "onshore_payment_order": "an onshore payment order",
    }.get(forum, forum)


__all__ = ["WATERMARK", "ClaimPack", "build_claim_pack", "choose_forum"]
