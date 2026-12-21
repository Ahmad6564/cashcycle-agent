"""Validator contracts (blueprint 5.1).

These Pydantic models are the typed boundary between the deterministic checks
(PINT AE rules + PO/DN matching) and the LLM explanation step. ``ValidatorLLMOutput``
is the schema the model must return; anything else is rejected and retried
(hard rule 5).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Severity = Literal["error", "warning", "info"]
MismatchType = Literal[
    "qty", "price", "missing_line", "extra_line", "no_po", "no_dn", "no_signoff"
]
FixableBy = Literal["system", "staff", "buyer"]


class RuleFinding(BaseModel):
    """One PINT AE rule result (from Schematron or the Python fallback)."""

    rule_id: str
    severity: Severity
    message: str
    location: str | None = None


class Mismatch(BaseModel):
    """A discrepancy between the invoice and its PO/DN."""

    type: MismatchType
    line_ref: str | None = None
    invoice_value: Any | None = None
    doc_value: Any | None = None
    detail: str | None = None


class AutoFix(BaseModel):
    field: str
    new_value: Any


class ValidationIssue(BaseModel):
    """Human-facing, LLM-authored explanation of a single problem."""

    code: str
    severity: Severity
    plain_english: str
    plain_arabic: str
    suggested_fix: str
    fixable_by: FixableBy
    auto_fix: AutoFix | None = None


class ValidatorLLMOutput(BaseModel):
    """Exact JSON contract the explanation prompt must return."""

    issues: list[ValidationIssue] = Field(default_factory=list)


class ValidationReport(BaseModel):
    """Full result persisted to ``invoices.validation_result``."""

    passed: bool
    pint_ae_version: str
    rule_findings: list[RuleFinding] = Field(default_factory=list)
    mismatches: list[Mismatch] = Field(default_factory=list)
    issues: list[ValidationIssue] = Field(default_factory=list)
    auto_fixed: list[AutoFix] = Field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(f.severity == "error" for f in self.rule_findings) or bool(
            self.mismatches
        )


__all__ = [
    "AutoFix",
    "FixableBy",
    "Mismatch",
    "MismatchType",
    "RuleFinding",
    "Severity",
    "ValidationIssue",
    "ValidationReport",
    "ValidatorLLMOutput",
]
