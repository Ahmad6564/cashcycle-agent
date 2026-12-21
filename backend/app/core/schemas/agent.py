"""Agent I/O contracts (blueprint 5).

An agent never mutates state. It returns an :class:`AgentResult` carrying
*proposals*: state-machine events to emit and actions to route through the
Approval Gate. The caller (worker/orchestrator) applies them. This keeps every
agent pure with respect to the database and trivially unit-testable.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from app.core.enums import ActionType, RiskLevel

if TYPE_CHECKING:  # avoid importing runtime handles at module load
    from app.agents.base import LLMClient
    from app.core.audit import AuditLogger
    from app.core.pii import PiiMasker


class StateEventProposal(BaseModel):
    """A domain event the state machine should process next."""

    event_type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = None


class ActionProposal(BaseModel):
    """A side-effect to route through the Approval Gate (blueprint 6)."""

    type: ActionType
    tenant_id: uuid.UUID
    payload: dict[str, Any] = Field(default_factory=dict)
    rationale: str = ""
    risk_level: RiskLevel = RiskLevel.HIGH
    proposed_by: str = "agent:unknown"
    invoice_id: uuid.UUID | None = None
    buyer_id: uuid.UUID | None = None
    # When set, overrides the policy-computed value (rarely needed).
    requires_approval: bool | None = None


class AgentResult(BaseModel):
    """What every agent returns."""

    events: list[StateEventProposal] = Field(default_factory=list)
    actions: list[ActionProposal] = Field(default_factory=list)
    facts: dict[str, Any] = Field(default_factory=dict)
    confidence: float = 1.0
    rationale: str = ""


@dataclass
class AgentContext:
    """Everything an agent run needs, with no live DB session required.

    Data is passed as plain dicts (``invoice``, ``buyer``, ``supporting_docs``)
    so agents can be exercised from fixtures. Live handles (``llm``, ``masker``,
    ``audit``) are optional: pure agents and tests may omit them.
    """

    tenant_id: uuid.UUID
    invoice: dict[str, Any] = field(default_factory=dict)
    buyer: dict[str, Any] = field(default_factory=dict)
    supplier: dict[str, Any] = field(default_factory=dict)
    supporting_docs: list[dict[str, Any]] = field(default_factory=list)
    policy: dict[str, Any] = field(default_factory=dict)
    now: datetime | None = None
    today: date | None = None
    known_tins: set[str] = field(default_factory=set)
    # Free-form per-run parameters (e.g. the chase level index for the Collector).
    params: dict[str, Any] = field(default_factory=dict)
    llm: LLMClient | None = None
    masker: PiiMasker | None = None
    audit: AuditLogger | None = None


__all__ = [
    "ActionProposal",
    "AgentContext",
    "AgentResult",
    "StateEventProposal",
]
