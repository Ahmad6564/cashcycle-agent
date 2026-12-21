"""PINT AE business-rule checks — Python fallback (blueprint 5.1).

A deterministic approximation of the most material UAE PINT AE rules, operating
on the canonical invoice dict (the same shape the UBL builder consumes). Each
violation is a :class:`RuleFinding` with a stable ``rule_id`` so the seed's
planted defects can assert exact rule hits (Phase 1 acceptance criteria).

Rule ids are namespaced ``AE-R-NNN``. They are *not* the official Peppol rule
identifiers (BR-AE-xx); swap in the Schematron to get those. The severities and
intent, however, track the real rules closely.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from app.core.schemas.validation import RuleFinding

RULES_VERSION = "1.0.3-fallback"

_TRN_RE = re.compile(r"^\d{15}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_VALID_TAX_CATEGORIES = {"S", "Z", "E", "O", "R"}
_ZERO_RATE_CATEGORIES = {"Z", "E", "O"}
_EMIRATES = {
    "abu dhabi",
    "dubai",
    "sharjah",
    "ajman",
    "umm al quwain",
    "ras al khaimah",
    "fujairah",
}
_CENT = Decimal("0.01")


def _dec(value: Any, default: str = "0") -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(default)


def check(invoice: dict[str, Any]) -> list[RuleFinding]:
    """Return every rule violation for ``invoice`` (empty list == compliant)."""
    findings: list[RuleFinding] = []
    add = findings.append

    supplier = invoice.get("supplier") or {}
    buyer = invoice.get("buyer") or {}
    lines = invoice.get("lines") or []

    # AE-R-001 supplier TRN present and 15 digits.
    trn = str(supplier.get("trn") or "")
    if not _TRN_RE.match(trn):
        add(RuleFinding(
            rule_id="AE-R-001", severity="error",
            message="Supplier VAT TRN must be present and exactly 15 digits.",
            location="supplier.trn",
        ))

    # AE-R-002 supplier TIN (corporate-tax reg no, first 10 digits) present.
    tin = re.sub(r"\D", "", str(supplier.get("tin") or ""))
    if len(tin) < 10:
        add(RuleFinding(
            rule_id="AE-R-002", severity="error",
            message="Supplier TIN (tax identification number) needs at least 10 digits.",
            location="supplier.tin",
        ))

    # AE-R-003 buyer name present.
    if not str(buyer.get("name") or "").strip():
        add(RuleFinding(
            rule_id="AE-R-003", severity="error",
            message="Buyer (customer) legal name is required.",
            location="buyer.name",
        ))

    # AE-R-004 invoice number present.
    if not str(invoice.get("number") or "").strip():
        add(RuleFinding(
            rule_id="AE-R-004", severity="error",
            message="Invoice number is required.", location="number",
        ))

    # AE-R-005 issue date present and ISO yyyy-mm-dd.
    issue = str(invoice.get("issue_date") or "")
    if not _DATE_RE.match(issue):
        add(RuleFinding(
            rule_id="AE-R-005", severity="error",
            message="Issue date must be present in ISO format (YYYY-MM-DD).",
            location="issue_date",
        ))

    # AE-R-006 due date, when present, not before issue date.
    due = str(invoice.get("due_date") or "")
    if _DATE_RE.match(issue) and _DATE_RE.match(due) and due < issue:
        add(RuleFinding(
            rule_id="AE-R-006", severity="error",
            message="Payment due date cannot be earlier than the issue date.",
            location="due_date",
        ))

    # AE-R-007 currency is a 3-letter ISO code.
    if not _CURRENCY_RE.match(str(invoice.get("currency") or "")):
        add(RuleFinding(
            rule_id="AE-R-007", severity="error",
            message="Document currency must be a 3-letter ISO 4217 code (e.g. AED).",
            location="currency",
        ))

    # AE-R-008 at least one line.
    if not lines:
        add(RuleFinding(
            rule_id="AE-R-008", severity="error",
            message="An invoice must have at least one line item.", location="lines",
        ))

    # AE-R-009/010/011 per-line checks.
    for i, line in enumerate(lines):
        loc = f"lines[{i}]"
        if not str(line.get("description") or "").strip():
            add(RuleFinding(
                rule_id="AE-R-009", severity="error",
                message="Each line must have a description.", location=loc,
            ))
        if _dec(line.get("qty")) <= 0 or _dec(line.get("unit_price")) < 0:
            add(RuleFinding(
                rule_id="AE-R-009", severity="error",
                message="Line quantity must be > 0 and unit price must be >= 0.",
                location=loc,
            ))
        category = str(line.get("tax_category") or "").upper()
        if category not in _VALID_TAX_CATEGORIES:
            add(RuleFinding(
                rule_id="AE-R-010", severity="error",
                message=(
                    "Line tax category code must be one of S, Z, E, O, R "
                    f"(got {line.get('tax_category')!r})."
                ),
                location=loc,
            ))
        else:
            rate = _dec(line.get("vat_rate"))
            if category == "S" and rate <= 0:
                add(RuleFinding(
                    rule_id="AE-R-011", severity="error",
                    message="Standard-rated (S) line must carry a VAT rate above 0%.",
                    location=loc,
                ))
            if category in _ZERO_RATE_CATEGORIES and rate != 0:
                add(RuleFinding(
                    rule_id="AE-R-011", severity="error",
                    message=f"{category}-category line must have a 0% VAT rate.",
                    location=loc,
                ))

    # AE-R-012 declared VAT total equals the sum of line VAT.
    computed_vat = sum(
        (_dec(line.get("line_total")) * _dec(line.get("vat_rate")) / Decimal("100"))
        for line in lines
    ).quantize(_CENT) if lines else Decimal("0")
    declared_vat = _dec(invoice.get("vat_amount")).quantize(_CENT)
    if lines and abs(declared_vat - computed_vat) > _CENT:
        add(RuleFinding(
            rule_id="AE-R-012", severity="error",
            message=(
                f"Declared VAT {declared_vat} does not match the sum of line VAT "
                f"{computed_vat}."
            ),
            location="vat_amount",
        ))

    # AE-R-013 total equals subtotal + VAT.
    subtotal = _dec(invoice.get("subtotal")).quantize(_CENT)
    total = _dec(invoice.get("total")).quantize(_CENT)
    if abs(total - (subtotal + declared_vat)) > _CENT:
        add(RuleFinding(
            rule_id="AE-R-013", severity="error",
            message=f"Total {total} must equal subtotal {subtotal} + VAT {declared_vat}.",
            location="total",
        ))

    # AE-R-014 supplier address names a UAE emirate.
    emirate = str((supplier.get("address") or {}).get("emirate") or "").strip().lower()
    if emirate not in _EMIRATES:
        add(RuleFinding(
            rule_id="AE-R-014", severity="error",
            message="Supplier address must include a valid UAE emirate.",
            location="supplier.address.emirate",
        ))

    return findings


__all__ = ["RULES_VERSION", "check"]
