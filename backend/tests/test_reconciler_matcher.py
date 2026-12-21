"""Reconciler matcher + bank CSV adapter (blueprint 5.5/8). Pure, no database."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from app.adapters.bank import ingest_csv
from app.agents.reconciler.matcher import BankLineInput, OpenInvoice, classify, match


def _inv(total, paid="0", retention="0", number="INV-2026-1000", name="Marina Towers",
         expected=None) -> OpenInvoice:
    return OpenInvoice(
        id=uuid.uuid4(), number=number, total=Decimal(total), paid_amount=Decimal(paid),
        retention_amount=Decimal(retention), buyer_name=name,
        expected_payment_date=expected,
    )


def _line(
    amount, reference=None, counterparty=None, txn=date(2026, 2, 5)
) -> BankLineInput:
    return BankLineInput(
        id=uuid.uuid4(), amount=Decimal(amount), reference=reference,
        counterparty=counterparty, txn_date=txn,
    )


def test_exact_reference_match_is_full_and_high_confidence() -> None:
    inv = _inv("5250.00")
    decision = match(_line("5250.00", reference="Payment for INV-2026-1000"), [inv])
    assert decision is not None
    assert decision.method == "exact_ref" and decision.confidence == 0.98
    assert decision.match_type == "full" and not decision.needs_review


def test_amount_match_without_reference() -> None:
    inv = _inv("5250.00", name="Marina Towers FM", expected=date(2026, 2, 3))
    decision = match(_line("5250.00", counterparty="Marina Towers FM LLC"), [inv])
    assert decision.method == "amount_date" and decision.match_type == "full"
    assert decision.confidence == 0.9


def test_partial_payment() -> None:
    inv = _inv("10000.00")
    decision = match(_line("4000.00", reference="INV-2026-1000"), [inv])
    assert decision.match_type == "partial"
    assert decision.amount_applied == Decimal("4000.00")


def test_short_payment_within_five_percent() -> None:
    inv = _inv("10000.00")
    decision = match(_line("9600.00", reference="INV-2026-1000"), [inv])
    assert decision.match_type == "short"


def test_overpayment_flagged_for_review() -> None:
    inv = _inv("1000.00")
    decision = match(_line("1500.00", reference="INV-2026-1000"), [inv])
    assert decision.match_type == "overpay" and decision.needs_review


def test_retention_payment() -> None:
    inv = _inv("10000.00", retention="1000.00")  # retention held back
    decision = match(_line("9000.00", reference="INV-2026-1000"), [inv])
    assert decision.match_type == "retention"


def test_duplicate_when_invoice_already_settled() -> None:
    settled = _inv("1000.00", paid="1000.00")
    decision = classify(_line("1000.00"), settled, method="exact_ref", confidence=0.98)
    assert decision.match_type == "duplicate" and decision.needs_review


def test_ambiguous_equal_amounts_need_review() -> None:
    a = _inv("5000.00", number="INV-A", name="Alpha")
    b = _inv("5000.00", number="INV-B", name="Beta")
    decision = match(_line("5000.00"), [a, b])
    assert decision.needs_review and decision.confidence < 0.9


def test_no_candidate_is_unmatched() -> None:
    assert match(_line("777.00", reference="unknown"), [_inv("5250.00")]) is None


def test_csv_ingest_parses_rows_and_skips_bad() -> None:
    csv_text = (
        "date,amount,reference,counterparty\n"
        "2026-02-05,5250.00,INV-2026-1000,Marina Towers\n"
        "bad,notanumber,x,y\n"
        "06/02/2026,1,REF2,Buyer Two\n"
    )
    parsed = ingest_csv(csv_text)
    assert len(parsed.lines) == 2 and len(parsed.skipped) == 1
    assert parsed.lines[0]["amount"] == Decimal("5250.00")
    assert parsed.lines[0]["txn_date"] == date(2026, 2, 5)
