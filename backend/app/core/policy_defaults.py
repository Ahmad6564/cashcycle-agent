"""Default tenant policy (blueprint §3.3).

Policy is *data*, not code (hard rule 6): this dict is only the seed value
written into `tenants.policy`; the running system always reads the DB row.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Any

DEFAULT_TENANT_POLICY: dict[str, Any] = {
    "auto_send_internal_requests": True,
    # e.g. ["L0", "L1"] to auto-send gentle reminders; MVP default: none.
    "auto_send_chase_levels": [],
    "chase_cadence_profile": "default",
    "escalation": {"l1_days_overdue": 7, "l2_days_overdue": 21, "l3_days_overdue": 45},
    "early_payment_discount_pct_max": 2.0,
    "max_messages_per_buyer_per_week": 2,
    "quiet_hours": {"start": "18:00", "end": "08:00", "tz": "Asia/Dubai"},
    "working_days": ["Mon", "Tue", "Wed", "Thu", "Fri"],
    "language_fallback": "en",
}

#: Read-only view for callers that must not mutate the defaults in place.
FROZEN_DEFAULT_TENANT_POLICY = MappingProxyType(DEFAULT_TENANT_POLICY)

__all__ = ["DEFAULT_TENANT_POLICY", "FROZEN_DEFAULT_TENANT_POLICY"]
