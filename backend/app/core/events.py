"""Event vocabulary and the in-process event bus (blueprint 4, hard rule 7).

The :class:`EventType` string values are the single source of truth for the
names used by the state machine, the agents and the worker. The bus persists
every event to the ``events`` table (making re-delivery a no-op via the
``idempotency_key`` unique constraint) and dispatches to registered handlers.

Module import is DB-free: the SQLAlchemy models are imported lazily inside the
persistence helpers so the state machine and tests can import the vocabulary
without a database.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class EventType(StrEnum):
    # --- Lifecycle triggers (consumed by the state machine) --------------
    INVOICE_VALIDATE_REQUESTED = "invoice.validate_requested"
    VALIDATOR_PASSED = "validator.passed"
    VALIDATOR_FAILED = "validator.failed"
    DOCS_COLLECTED = "docs.collected"
    ASP_ACCEPTED = "asp.accepted"
    ASP_REJECTED = "asp.rejected"
    BUYER_ACK = "buyer.ack"
    BUYER_REJECTED = "buyer.rejected"
    TIMER_CHASE_DUE = "timer.chase_due"
    MESSAGE_INBOUND = "message.inbound"
    DISPUTE_RESOLVED = "dispute.resolved"
    BANK_MATCH_APPLIED = "bank.match_applied"
    TIMER_PROMISE_CHECK = "timer.promise_check"
    TIMER_OVERDUE_CHECK = "timer.overdue_check"
    USER_WRITE_OFF = "user.write_off"

    # --- Effects (emitted by transitions, consumed by agents/worker) -----
    VALIDATOR_RUN = "validator.run"
    DOC_COLLECTOR_RUN = "doc_collector.run"
    ASP_SUBMIT = "asp.submit"
    APNAVIGATOR_PREDICT = "apnavigator.predict"
    COLLECTOR_PROPOSE_CHASE = "collector.propose_chase"
    VALIDATOR_RERUN_AGAINST_DISPUTE = "validator.rerun_against_dispute"
    ESCALATION_PROPOSE = "escalation.propose"


@dataclass
class DomainEvent:
    """A single event instance flowing through the bus."""

    type: str
    tenant_id: uuid.UUID
    payload: dict[str, Any] = field(default_factory=dict)
    idempotency_key: str | None = None
    invoice_id: uuid.UUID | None = None


Handler = Callable[["AsyncSession", DomainEvent], Awaitable[None]]


class EventBus:
    """Synchronous-registration, async-dispatch in-process bus.

    Handlers are registered by event type at startup. :meth:`publish` persists
    the event and then dispatches it. Persistence is idempotent: a duplicate
    ``idempotency_key`` for a tenant is swallowed and not re-dispatched.
    """

    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = {}

    def register(self, event_type: str, handler: Handler) -> None:
        self._handlers.setdefault(str(event_type), []).append(handler)

    def handlers_for(self, event_type: str) -> list[Handler]:
        return list(self._handlers.get(str(event_type), []))

    async def publish(self, session: AsyncSession, event: DomainEvent) -> bool:
        """Persist and dispatch. Returns False if deduplicated by idem key."""
        stored = await self._persist(session, event)
        if not stored:
            return False
        for handler in self.handlers_for(event.type):
            await handler(session, event)
        return True

    async def _persist(self, session: AsyncSession, event: DomainEvent) -> bool:
        from sqlalchemy import select
        from sqlalchemy.exc import IntegrityError

        from app.core.models import Event

        if event.idempotency_key is not None:
            existing = await session.execute(
                select(Event.id).where(
                    Event.tenant_id == event.tenant_id,
                    Event.idempotency_key == event.idempotency_key,
                )
            )
            if existing.first() is not None:
                return False

        row = Event(
            tenant_id=event.tenant_id,
            type=str(event.type),
            payload=event.payload,
            idempotency_key=event.idempotency_key,
        )
        session.add(row)
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()
            return False
        return True


#: Process-wide default bus. Handlers register against this at worker startup.
bus = EventBus()


__all__ = ["DomainEvent", "EventBus", "EventType", "Handler", "bus"]
