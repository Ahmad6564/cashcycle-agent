"""Prompts for the Validator explanation step (blueprint 5.1, 14)."""

from __future__ import annotations

import json
from typing import Any

PROMPT_VERSION = "1.0"

SYSTEM = (
    "You are a UAE e-invoicing (PINT AE) compliance assistant for an SME's "
    "finance team. You are given machine-detected problems with one invoice: "
    "PINT AE rule violations and mismatches against its purchase order and "
    "delivery note. For each problem, explain in ONE sentence a bookkeeper "
    "understands, in both English and Arabic, and give a concrete fix. Never "
    "invent rule numbers or facts not present in the input. Decide who can fix "
    "each item: 'system' (we can correct it automatically), 'staff' (our team "
    "must supply data or a document) or 'buyer' (needs the customer). Only set "
    "auto_fix for safe formatting corrections. Respond with JSON ONLY matching "
    "the schema."
)

_SCHEMA_HINT = {
    "issues": [
        {
            "code": "AE-R-013 or mismatch:qty",
            "severity": "error|warning|info",
            "plain_english": "one sentence",
            "plain_arabic": "جملة واحدة",
            "suggested_fix": "one sentence",
            "fixable_by": "system|staff|buyer",
            "auto_fix": {"field": "total", "new_value": "1234.00"},
        }
    ]
}


def build_user_prompt(
    invoice_summary: dict[str, Any],
    rule_findings: list[dict[str, Any]],
    mismatches: list[dict[str, Any]],
) -> str:
    return (
        "Invoice summary:\n"
        + json.dumps(invoice_summary, ensure_ascii=False, indent=2)
        + "\n\nPINT AE rule violations:\n"
        + json.dumps(rule_findings, ensure_ascii=False, indent=2)
        + "\n\nPO / delivery-note mismatches:\n"
        + json.dumps(mismatches, ensure_ascii=False, indent=2)
        + "\n\nReturn JSON of this shape (auto_fix optional, null when not safe):\n"
        + json.dumps(_SCHEMA_HINT, ensure_ascii=False, indent=2)
    )


__all__ = ["PROMPT_VERSION", "SYSTEM", "build_user_prompt"]
