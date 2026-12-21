"""Escalation policy loading (blueprint 5.6).

Loads ``app/rules/escalation.yaml`` once: the per-level thresholds and allowed
options, discount/financing parameters, and the advisory small-claims forum
rules. Policy is data, not code (hard rule 6).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from app.core.enums import ActionType

_RULES_DIR = Path(__file__).resolve().parents[1].parent / "rules"
_ESCALATION_FILE = _RULES_DIR / "escalation.yaml"

# Map an escalation option to the Approval-Gate action it becomes.
OPTION_ACTION = {
    "early_payment_discount": ActionType.SEND_ESCALATION_OFFER,
    "financing_referral": ActionType.SEND_FINANCING_REFERRAL,
    "small_claims_pack": ActionType.FILE_CLAIM_DRAFT,
}


@dataclass(frozen=True)
class LevelConfig:
    level: int
    days_overdue: int
    options: tuple[str, ...]


@dataclass(frozen=True)
class EscalationConfig:
    levels: dict[int, LevelConfig]
    early_payment_max_pct: float
    early_payment_validity_days: int
    financing_advance_pct: float
    forum_rules: dict[str, dict]
    high_risk_reliability_below: float

    def level(self, level: int) -> LevelConfig:
        return self.levels.get(level, self.levels[max(self.levels)])


@lru_cache(maxsize=1)
def get_escalation_config() -> EscalationConfig:
    raw = yaml.safe_load(_ESCALATION_FILE.read_text(encoding="utf-8"))
    levels = {
        int(k): LevelConfig(int(k), int(v["days_overdue"]), tuple(v["options"]))
        for k, v in raw["levels"].items()
    }
    epd = raw.get("early_payment_discount", {})
    fin = raw.get("financing_referral", {})
    return EscalationConfig(
        levels=levels,
        early_payment_max_pct=float(epd.get("max_pct", 2.0)),
        early_payment_validity_days=int(epd.get("validity_days", 7)),
        financing_advance_pct=float(fin.get("estimated_advance_pct", 80)),
        forum_rules=raw.get("small_claims", {}).get("forum_rules", {}),
        high_risk_reliability_below=float(raw.get("high_risk_reliability_below", 40)),
    )


__all__ = ["OPTION_ACTION", "EscalationConfig", "LevelConfig", "get_escalation_config"]
