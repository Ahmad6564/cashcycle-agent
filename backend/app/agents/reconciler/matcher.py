"""Payment matching logic (blueprint 5.5). Pure and deterministic.

Given one bank line and the tenant's currently open invoices, decide which
invoice it pays and how. The pipeline stops at the first confident result:

1. **exact_ref** — the invoice number appears in the payment reference (0.98).
2. **amount_date** — the amount equals a single open invoice's balance, aided by
   counterparty name and proximity to the expected payment date (0.9 / 0.85).

Anything weaker is returned for human review. The chosen invoice is then
classified: full, retention, short, partial, overpay or duplicate.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from rapidfuzz import fuzz

COUNTERPARTY_MATCH = 70.0
SHORT_FLOOR = Decimal("0.95")  # >= 95% of balance paid == "short", below == partial


@dataclass
class BankLineInput:
    id: Any
    amount: Decimal
    reference: str | None
    counterparty: str | None
    txn_date: date | None
    currency: str = "AED"


@dataclass
class OpenInvoice:
    id: Any
    number: str
    total: Decimal
    paid_amount: Decimal
    retention_amount: Decimal
    buyer_name: str
    expected_payment_date: date | None

    @property
    def open_balance(self) -> Decimal:
        return self.total - self.paid_amount


@dataclass
class MatchDecision:
    invoice_id: Any
    amount_applied: Decimal
    confidence: float
    method: str
    match_type: str
    needs_review: bool
    reason: str = ""


def _norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _tol(balance: Decimal) -> Decimal:
    return max(Decimal("0.01"), (balance.copy_abs() * Decimal("0.005")))


def _days_apart(a: date | None, b: date | None) -> int | None:
    if a is None or b is None:
        return None
    return abs((a - b).days)


def classify(line: BankLineInput, inv: OpenInvoice, *, method: str, confidence: float,
             needs_review: bool = False) -> MatchDecision:
    amount = line.amount
    ob = inv.open_balance
    tol = _tol(ob if ob > 0 else inv.total)

    if ob <= tol:
        # Already settled: this payment is a likely duplicate.
        return MatchDecision(
            inv.id, Decimal("0"), min(confidence, 0.6), method, "duplicate",
            needs_review=True, reason="invoice already settled",
        )

    retention_due = inv.total - inv.retention_amount - inv.paid_amount
    if abs(amount - ob) <= tol:
        match_type, applied = "full", ob
    elif inv.retention_amount > 0 and abs(amount - retention_due) <= tol:
        match_type, applied = "retention", amount
    elif amount > ob + tol:
        match_type, applied, needs_review = "overpay", ob, True
    elif amount >= ob * SHORT_FLOOR:
        match_type, applied = "short", amount
    else:
        match_type, applied = "partial", amount

    return MatchDecision(
        inv.id, applied, confidence, method, match_type, needs_review,
        reason=f"{match_type} vs balance {ob}",
    )


def match(line: BankLineInput, candidates: list[OpenInvoice]) -> MatchDecision | None:
    """Return the best match decision for a bank line, or None if unmatched."""
    if not candidates:
        return None

    # 1. Exact reference.
    ref = _norm(line.reference)
    if ref:
        hits = [
            inv for inv in candidates
            if _norm(inv.number) and _norm(inv.number) in ref
        ]
        if len(hits) == 1:
            return classify(line, hits[0], method="exact_ref", confidence=0.98)

    # 2. Amount match against a single open balance.
    amount = line.amount
    exact_amount = [
        inv for inv in candidates
        if abs(inv.open_balance - amount) <= _tol(inv.open_balance)
    ]
    if len(exact_amount) == 1:
        inv = exact_amount[0]
        strong = _supported(line, inv)
        return classify(
            line, inv, method="amount_date", confidence=0.9 if strong else 0.85
        )
    if len(exact_amount) > 1:
        inv = _best_by_context(line, exact_amount)
        return classify(
            line, inv, method="amount_date", confidence=0.6, needs_review=True
        )

    # 3. Counterparty-only candidate (amount differs) → review.
    cp = [inv for inv in candidates if _cp_score(line, inv) >= COUNTERPARTY_MATCH]
    if len(cp) == 1:
        return classify(
            line, cp[0], method="amount_date", confidence=0.7, needs_review=True
        )

    return None


def _cp_score(line: BankLineInput, inv: OpenInvoice) -> float:
    if not line.counterparty or not inv.buyer_name:
        return 0.0
    return float(fuzz.token_set_ratio(line.counterparty, inv.buyer_name))


def _supported(line: BankLineInput, inv: OpenInvoice) -> bool:
    cp_ok = _cp_score(line, inv) >= COUNTERPARTY_MATCH
    days = _days_apart(line.txn_date, inv.expected_payment_date)
    date_ok = days is not None and days <= 5
    return cp_ok or date_ok


def _best_by_context(line: BankLineInput, invoices: list[OpenInvoice]) -> OpenInvoice:
    def key(inv: OpenInvoice) -> tuple[float, int]:
        days = _days_apart(line.txn_date, inv.expected_payment_date)
        return (_cp_score(line, inv), -(days if days is not None else 999))

    return max(invoices, key=key)


__all__ = ["BankLineInput", "MatchDecision", "OpenInvoice", "classify", "match"]
