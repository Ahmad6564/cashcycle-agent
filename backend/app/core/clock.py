"""Tenant-scoped virtual clock (blueprint 11).

All time-dependent logic reads ``now()`` / ``today()`` from here rather than
calling ``datetime.now()`` directly. That single indirection is what lets the
demo advance a tenant's clock (``POST /api/demo/advance-clock``) so chase
timers, promise checks and overdue sweeps fire instantly instead of over real
days.

The virtual offset is process-local state, deliberately: it exists only for
the demo and tests. In production every offset is zero and ``now()`` is simply
the wall clock.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.config import get_settings

#: Per-tenant virtual offset. Keyed by tenant id; absent means "real time".
_OFFSETS: dict[uuid.UUID, timedelta] = {}


def now(tenant_id: uuid.UUID | None = None) -> datetime:
    """Current instant as a timezone-aware UTC datetime.

    When ``tenant_id`` has a virtual offset (set via :func:`advance` or
    :func:`set_offset`) it is added, so the whole system sees the shifted time
    for that tenant only.
    """
    base = datetime.now(UTC)
    if tenant_id is not None and tenant_id in _OFFSETS:
        return base + _OFFSETS[tenant_id]
    return base


def today(tenant_id: uuid.UUID | None = None, tz: str | None = None) -> date:
    """Current calendar date in the tenant's timezone (default ``Asia/Dubai``)."""
    zone = ZoneInfo(tz or get_settings().default_timezone)
    return now(tenant_id).astimezone(zone).date()


def advance(tenant_id: uuid.UUID, days: int = 0, *, seconds: int = 0) -> timedelta:
    """Move a tenant's virtual clock forward (demo helper). Returns new offset."""
    offset = _OFFSETS.get(tenant_id, timedelta()) + timedelta(days=days, seconds=seconds)
    _OFFSETS[tenant_id] = offset
    return offset


def set_offset(tenant_id: uuid.UUID, offset: timedelta) -> None:
    """Set a tenant's virtual offset to an absolute value."""
    _OFFSETS[tenant_id] = offset


def get_offset(tenant_id: uuid.UUID) -> timedelta:
    return _OFFSETS.get(tenant_id, timedelta())


def reset(tenant_id: uuid.UUID | None = None) -> None:
    """Clear one tenant's offset, or all of them when ``tenant_id`` is None."""
    if tenant_id is None:
        _OFFSETS.clear()
    else:
        _OFFSETS.pop(tenant_id, None)


def days_between(start: date, end: date) -> int:
    """Signed day count ``end - start`` (negative when ``end`` precedes ``start``)."""
    return (end - start).days


__all__ = [
    "advance",
    "days_between",
    "get_offset",
    "now",
    "reset",
    "set_offset",
    "today",
]
