"""PO / delivery-note matching (blueprint 5.1 step 3).

Deterministic, LLM-free. For each invoice line we find the best PO line by
description similarity (rapidfuzz >= 85) and compare quantity and unit price;
delivery-note quantities are checked against invoiced quantities. Missing
documents and unmatched lines are reported with their own mismatch types.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from rapidfuzz import fuzz

from app.core.schemas.validation import Mismatch

MATCH_THRESHOLD = 85.0


def _d(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal("0")


def _docs_of_type(docs: list[dict[str, Any]], doc_type: str) -> list[dict[str, Any]]:
    return [d for d in docs if str(d.get("type")) == doc_type]


def _best_line(
    description: str, candidates: list[dict[str, Any]]
) -> tuple[dict[str, Any] | None, float]:
    best: dict[str, Any] | None = None
    best_score = 0.0
    for cand in candidates:
        score = fuzz.token_sort_ratio(description, str(cand.get("description") or ""))
        if score > best_score:
            best, best_score = cand, score
    return best, best_score


def match_invoice_to_docs(
    invoice: dict[str, Any], docs: list[dict[str, Any]]
) -> list[Mismatch]:
    """Return every discrepancy between the invoice and its PO/DN/sign-off."""
    mismatches: list[Mismatch] = []

    po_docs = _docs_of_type(docs, "po")
    dn_docs = _docs_of_type(docs, "dn")
    signoffs = _docs_of_type(docs, "signoff")

    po_lines: list[dict[str, Any]] = []
    for po in po_docs:
        po_lines.extend((po.get("data") or {}).get("lines") or [])
    dn_lines: list[dict[str, Any]] = []
    for dn in dn_docs:
        dn_lines.extend((dn.get("data") or {}).get("lines") or [])

    if not po_docs:
        mismatches.append(Mismatch(type="no_po", detail="No purchase order on file."))
    if not dn_docs:
        mismatches.append(Mismatch(type="no_dn", detail="No delivery note on file."))
    if not signoffs:
        mismatches.append(
            Mismatch(type="no_signoff", detail="No completion sign-off on file.")
        )

    inv_lines = invoice.get("lines") or []
    matched_po_ids: set[int] = set()

    for i, line in enumerate(inv_lines):
        desc = str(line.get("description") or "")
        loc = f"lines[{i}]"

        if po_lines:
            po_line, score = _best_line(desc, po_lines)
            if po_line is None or score < MATCH_THRESHOLD:
                mismatches.append(
                    Mismatch(
                        type="missing_line", line_ref=loc, invoice_value=desc,
                        detail="Invoice line not found on the purchase order.",
                    )
                )
            else:
                matched_po_ids.add(id(po_line))
                if _d(line.get("qty")) != _d(po_line.get("qty")):
                    mismatches.append(
                        Mismatch(
                            type="qty", line_ref=loc,
                            invoice_value=str(line.get("qty")),
                            doc_value=str(po_line.get("qty")),
                            detail="Invoiced quantity differs from the PO.",
                        )
                    )
                if _d(line.get("unit_price")) != _d(po_line.get("unit_price")):
                    mismatches.append(
                        Mismatch(
                            type="price", line_ref=loc,
                            invoice_value=str(line.get("unit_price")),
                            doc_value=str(po_line.get("unit_price")),
                            detail="Unit price differs from the PO.",
                        )
                    )

        # Delivery note: invoiced qty must not exceed delivered qty.
        if dn_lines:
            dn_line, dn_score = _best_line(desc, dn_lines)
            over_delivered = (
                dn_line is not None
                and dn_score >= MATCH_THRESHOLD
                and _d(line.get("qty")) > _d(dn_line.get("qty"))
            )
            if over_delivered:
                mismatches.append(
                    Mismatch(
                        type="qty", line_ref=loc,
                        invoice_value=str(line.get("qty")),
                        doc_value=str(dn_line.get("qty")),
                        detail="Invoiced quantity exceeds the delivered quantity.",
                    )
                )

    # PO lines never invoiced (informational "extra" lines on the PO).
    for po_line in po_lines:
        if id(po_line) not in matched_po_ids:
            _best, score = _best_line(
                str(po_line.get("description") or ""),
                [{"description": line.get("description")} for line in inv_lines],
            )
            if score < MATCH_THRESHOLD:
                mismatches.append(
                    Mismatch(
                        type="extra_line",
                        invoice_value=None,
                        doc_value=str(po_line.get("description")),
                        detail="PO line was not invoiced.",
                    )
                )

    return mismatches


__all__ = ["MATCH_THRESHOLD", "match_invoice_to_docs"]
