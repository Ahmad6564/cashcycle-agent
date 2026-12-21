"""Audit log writer (blueprint 3.1, hard rule 3; §15 append-only).

Every LLM call, state transition and action decision lands in ``audit_events``.
The log is append-only: this module only inserts. Inputs are expected to be
PII-masked already (hard rule 4); :meth:`log_llm_call` asserts it defensively
before writing, so a masking bug fails loudly in tests rather than leaking.
"""

from __future__ import annotations

import hashlib
import uuid
from typing import TYPE_CHECKING, Any

from app.core.enums import AuditKind
from app.core.pii import assert_clean

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.agents.base import LLMResponse


def prompt_hash(system: str, user: str) -> str:
    return hashlib.sha256(f"{system}\x00{user}".encode()).hexdigest()[:16]


class AuditLogger:
    """Thin writer bound to a session. One per request/worker job."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def _write(
        self,
        *,
        tenant_id: uuid.UUID,
        actor: str,
        kind: AuditKind,
        details: dict[str, Any],
        ref_type: str | None = None,
        ref_id: Any | None = None,
    ) -> None:
        from app.core.models import AuditEvent

        self._session.add(
            AuditEvent(
                tenant_id=tenant_id,
                actor=actor,
                kind=str(kind),
                ref_type=ref_type,
                ref_id=_as_uuid(ref_id),
                details=details,
            )
        )
        await self._session.flush()

    async def log_llm_call(
        self,
        *,
        tenant_id: uuid.UUID,
        actor: str,
        system: str,
        user: str,
        response: LLMResponse,
        ref_type: str | None = None,
        ref_id: Any | None = None,
    ) -> None:
        # Defence in depth: inputs must already be masked.
        assert_clean(system)
        assert_clean(user)
        await self._write(
            tenant_id=tenant_id,
            actor=actor,
            kind=AuditKind.LLM_CALL,
            ref_type=ref_type,
            ref_id=ref_id,
            details={
                "model": response.model,
                "prompt_hash": prompt_hash(system, user),
                "input_masked": user,
                "output": response.text,
                "tokens_in": response.tokens_in,
                "tokens_out": response.tokens_out,
                "cost_usd": response.cost_usd,
                "latency_ms": response.latency_ms,
            },
        )

    async def log_state_transition(
        self,
        *,
        tenant_id: uuid.UUID,
        invoice_id: uuid.UUID,
        from_state: str,
        to_state: str,
        event_type: str,
        reason: str,
        actor: str = "system",
    ) -> None:
        await self._write(
            tenant_id=tenant_id,
            actor=actor,
            kind=AuditKind.STATE_TRANSITION,
            ref_type="invoice",
            ref_id=invoice_id,
            details={
                "from": from_state,
                "to": to_state,
                "event": event_type,
                "reason": reason,
            },
        )

    async def log_action_decision(
        self,
        *,
        tenant_id: uuid.UUID,
        action_id: uuid.UUID,
        decision: str,
        actor: str,
        detail: dict[str, Any] | None = None,
    ) -> None:
        await self._write(
            tenant_id=tenant_id,
            actor=actor,
            kind=AuditKind.ACTION_DECISION,
            ref_type="action",
            ref_id=action_id,
            details={"decision": decision, **(detail or {})},
        )

    async def log_action_executed(
        self,
        *,
        tenant_id: uuid.UUID,
        action_id: uuid.UUID,
        ok: bool,
        actor: str = "system",
        detail: dict[str, Any] | None = None,
    ) -> None:
        await self._write(
            tenant_id=tenant_id,
            actor=actor,
            kind=AuditKind.ACTION_EXECUTED,
            ref_type="action",
            ref_id=action_id,
            details={"ok": ok, **(detail or {})},
        )


def _as_uuid(value: Any | None) -> uuid.UUID | None:
    if value is None or isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


__all__ = ["AuditLogger", "prompt_hash"]
