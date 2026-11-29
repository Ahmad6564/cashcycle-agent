"""Job registry for the worker.

Timers (chase due, promise check, overdue sweep) and event handlers land here
from Phase 2. Every handler must be idempotent: jobs are keyed by event id and
may be re-delivered (blueprint hard rule 7).
"""

from __future__ import annotations

__all__: list[str] = []
