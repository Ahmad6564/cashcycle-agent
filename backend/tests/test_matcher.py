"""PO/DN matcher (blueprint 5.1 step 3). No database."""

from __future__ import annotations

from app.agents.validator.matcher import match_invoice_to_docs


def _invoice() -> dict:
    return {
        "lines": [
            {"description": "Gypsum partition", "qty": 10, "unit_price": "100"},
            {"description": "LED lighting", "qty": 5, "unit_price": "200"},
        ]
    }


def _matching_docs() -> list[dict]:
    return [
        {"type": "po", "data": {"lines": [
            {"description": "Gypsum partition", "qty": 10, "unit_price": "100"},
            {"description": "LED lighting", "qty": 5, "unit_price": "200"},
        ]}},
        {"type": "dn", "data": {"lines": [
            {"description": "Gypsum partition", "qty": 10},
            {"description": "LED lighting", "qty": 5},
        ]}},
        {"type": "signoff", "data": {}},
    ]


def test_clean_invoice_matches_cleanly() -> None:
    assert match_invoice_to_docs(_invoice(), _matching_docs()) == []


def test_quantity_mismatch_detected() -> None:
    docs = _matching_docs()
    docs[0]["data"]["lines"][0]["qty"] = 4  # PO says 4, invoice says 10
    types = {m.type for m in match_invoice_to_docs(_invoice(), docs)}
    assert "qty" in types


def test_price_mismatch_detected() -> None:
    docs = _matching_docs()
    docs[0]["data"]["lines"][1]["unit_price"] = "999"
    types = {m.type for m in match_invoice_to_docs(_invoice(), docs)}
    assert "price" in types


def test_missing_documents_flagged() -> None:
    types = {m.type for m in match_invoice_to_docs(_invoice(), [])}
    assert {"no_po", "no_dn", "no_signoff"} <= types


def test_invoice_line_absent_from_po_is_missing_line() -> None:
    inv = _invoice()
    inv["lines"].append(
        {"description": "Unlisted extra works", "qty": 1, "unit_price": "900"}
    )
    types = {m.type for m in match_invoice_to_docs(inv, _matching_docs())}
    assert "missing_line" in types


def test_over_delivery_billing_flagged_via_dn() -> None:
    docs = _matching_docs()
    docs[1]["data"]["lines"][0]["qty"] = 6  # only 6 delivered, invoiced 10
    types = {m.type for m in match_invoice_to_docs(_invoice(), docs)}
    assert "qty" in types
