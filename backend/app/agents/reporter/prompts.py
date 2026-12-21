"""Reporter narrative prompt (blueprint 5.7).

The LLM writes prose ONLY; every number is supplied to it and must be used
verbatim. It never calculates figures.
"""

from __future__ import annotations

import json
from typing import Any

PROMPT_VERSION = "1.0"

SYSTEM = (
    "You are an accounts-receivable analyst writing a short weekly update for an "
    "SME's finance team. Use ONLY the figures provided — never invent or "
    "recompute numbers. Be concrete and calm, 150 words or fewer. Lead with cash "
    "position and collections, then risks (overdue, aging), then the week ahead. "
    "Return JSON only: {\"narrative\": str}."
)


def build_user(figures: dict[str, Any]) -> str:
    return "This week's figures (use exactly):\n" + json.dumps(
        figures, ensure_ascii=False, indent=2
    )


__all__ = ["PROMPT_VERSION", "SYSTEM", "build_user"]
