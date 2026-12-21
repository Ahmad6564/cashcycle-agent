"""Chase cadence loading (blueprint 5.4).

Loads ``app/rules/chase_cadence.yaml`` once and exposes it as an ordered list of
:class:`ChaseLevel`. Timing is data, not code (hard rule 6): changing the
cadence needs no redeploy.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from app.core.enums import RiskLevel

_RULES_DIR = Path(__file__).resolve().parents[1].parent / "rules"
_CADENCE_FILE = _RULES_DIR / "chase_cadence.yaml"


@dataclass(frozen=True)
class ChaseLevel:
    name: str
    offset_days_from_due: int
    tone: str
    channel: str
    risk: RiskLevel
    cc_approver: bool = False


@lru_cache(maxsize=4)
def get_cadence(profile: str = "default") -> tuple[ChaseLevel, ...]:
    raw = yaml.safe_load(_CADENCE_FILE.read_text(encoding="utf-8"))
    levels = raw.get(profile) or raw["default"]
    return tuple(
        ChaseLevel(
            name=str(level["name"]),
            offset_days_from_due=int(level["offset_days_from_due"]),
            tone=str(level.get("tone", "polite")),
            channel=str(level.get("channel", "email")),
            risk=RiskLevel(str(level.get("risk", "low"))),
            cc_approver=bool(level.get("cc_approver", False)),
        )
        for level in levels
    )


def level_at(index: int, profile: str = "default") -> ChaseLevel | None:
    cadence = get_cadence(profile)
    if 0 <= index < len(cadence):
        return cadence[index]
    return None


__all__ = ["ChaseLevel", "get_cadence", "level_at"]
