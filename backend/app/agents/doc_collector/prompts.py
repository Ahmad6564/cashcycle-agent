"""Doc Collector internal-request template (blueprint 5.2).

Deterministic: turns the validator's staff-fixable issues and missing documents
into a clear internal request to the team. An LLM may later polish tone; it
never changes the list of what is required.
"""

from __future__ import annotations

PROMPT_VERSION = "1.0"


def build_request(*, number: str, needed: list[str], supplier: str) -> tuple[str, str]:
    subject = f"Action needed: invoice {number} can't be sent yet"
    lines = "\n".join(f"  - {item}" for item in needed)
    body = (
        f"Invoice {number} failed pre-send validation and needs the following "
        f"before it can go out:\n\n{lines}\n\n"
        f"Please reply with the missing document(s) or corrected details and we "
        f"will re-check and send the same day.\n\n{supplier} Accounts (automated)"
    )
    return subject, body


__all__ = ["PROMPT_VERSION", "build_request"]
