"""PII masking (blueprint 7, hard rule 4).

Personal data is replaced with stable tokens *before* any text reaches an LLM,
and the mapping is held only for the duration of a single call so the output
can be unmasked when rendered to a human or handed to an adapter. The mapping
is never persisted (checklist item in blueprint 15).

What is masked: email addresses, phone numbers, IBANs, Emirates-ID-like
numbers, and person names supplied by the caller (users and
``ap_profile.approvers``). What is deliberately *not* masked: company names and
invoice numbers, which the agents need in order to reason.

The masker is pure and deterministic given its inputs, which is what the
"no raw PII in audit inputs" test asserts against.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# --- Detection patterns --------------------------------------------------
# Order matters: IBAN and Emirates ID are matched before the generic phone
# pattern so their digits are not partially consumed.
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
# UAE IBAN: AE + 2 check digits + 19 digits (23 chars), spaces tolerated.
_IBAN_RE = re.compile(r"\bAE\d{2}(?:\s?\d){19}\b")
# Emirates ID: 784-YYYY-NNNNNNN-C (15 digits, hyphenated or run together).
_EMIRATES_ID_RE = re.compile(r"\b784[-\s]?\d{4}[-\s]?\d{7}[-\s]?\d\b")
# Phone: +971 / 0 followed by 8-11 digits, optional spaces/dashes.
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?971|0)(?:[\s\-]?\d){8,11}(?!\w)")

#: Token prefixes per category.
_PREFIX = {
    "EMAIL": "EMAIL",
    "IBAN": "IBAN",
    "EMIRATES_ID": "EID",
    "PHONE": "PHONE",
    "PERSON": "PERSON",
}


@dataclass
class MaskResult:
    """Masked text plus the token→original mapping needed to reverse it."""

    text: str
    mapping: dict[str, str] = field(default_factory=dict)

    def unmask(self, text: str | None = None) -> str:
        """Restore originals in ``text`` (defaults to the masked text itself)."""
        out = self.text if text is None else text
        # Replace longer tokens first to avoid EMAIL_1 clobbering EMAIL_10.
        for token in sorted(self.mapping, key=len, reverse=True):
            out = out.replace(token, self.mapping[token])
        return out


class PiiMasker:
    """Stateless masker. Construct per call with the known person names."""

    def __init__(self, person_names: list[str] | None = None) -> None:
        # Longest names first so "Ahmed Al Rashid" masks before "Ahmed".
        cleaned = sorted(
            {n.strip() for n in (person_names or []) if n and n.strip()},
            key=len,
            reverse=True,
        )
        self._person_res = [
            (name, re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE))
            for name in cleaned
        ]

    def mask(self, text: str | None) -> MaskResult:
        if not text:
            return MaskResult(text=text or "", mapping={})

        mapping: dict[str, str] = {}
        # Reuse one token per distinct original value within a call.
        reverse: dict[str, str] = {}
        counters: dict[str, int] = {}

        def token_for(category: str, value: str) -> str:
            if value in reverse:
                return reverse[value]
            counters[category] = counters.get(category, 0) + 1
            token = f"<<{_PREFIX[category]}_{counters[category]}>>"
            reverse[value] = token
            mapping[token] = value
            return token

        def sub(pattern: re.Pattern[str], category: str, s: str) -> str:
            return pattern.sub(lambda m: token_for(category, m.group(0)), s)

        out = text
        out = sub(_EMAIL_RE, "EMAIL", out)
        out = sub(_IBAN_RE, "IBAN", out)
        out = sub(_EMIRATES_ID_RE, "EMIRATES_ID", out)
        out = sub(_PHONE_RE, "PHONE", out)
        for original, pattern in self._person_res:
            out = pattern.sub(lambda m, v=original: token_for("PERSON", v), out)
        return MaskResult(text=out, mapping=mapping)


# --- Leak detection (used by tests and before audit writes) --------------
_LEAK_RES: tuple[re.Pattern[str], ...] = (
    _EMAIL_RE,
    _IBAN_RE,
    _EMIRATES_ID_RE,
    _PHONE_RE,
)


def find_pii(text: str | None) -> list[str]:
    """Return any raw email/IBAN/Emirates-ID/phone substrings still present.

    Person names are not pattern-detectable and are excluded here; callers that
    need name-leak checks pass the masked text through a :class:`PiiMasker`
    built with the same names and assert the mapping is empty.
    """
    if not text:
        return []
    found: list[str] = []
    for pattern in _LEAK_RES:
        found.extend(m.group(0) for m in pattern.finditer(text))
    return found


def assert_clean(text: str | None) -> None:
    """Raise ``AssertionError`` if ``text`` contains pattern-detectable PII."""
    leaks = find_pii(text)
    assert not leaks, f"PII leaked into LLM/audit input: {leaks}"


__all__ = ["MaskResult", "PiiMasker", "assert_clean", "find_pii"]
