"""The Approval Gate (blueprint 6, hard rule 2).

Nothing leaves the system except through an :class:`~app.core.models.ops.Action`
created here. :func:`propose` computes whether a human must approve (via
:mod:`app.core.policy`); if not, and the tenant policy allows, it executes
immediately. Execution is delegated to registered executors keyed by action
type, so adapters (email, ASP, …) plug in without the gate knowing their
details. High-risk actions require the ``approver`` role.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from app.core import policy
from app.core.audit import AuditLogger
from app.core.enums import ActionStatus, ActionType, RiskLevel, UserRole
from app.core.schemas.agent import ActionProposal

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.core.models import Action, User

#: An executor performs the side-effect and returns a detail dict for the audit.
Executor = Callable[["AsyncSession", "Action"], Awaitable[dict[str, Any]]]


class ApprovalGate:
    def __init__(self, session: AsyncSession, audit: AuditLogger | None = None) -> None:
        self._session = session
        self._audit = audit or AuditLogger(session)
        self._executors: dict[str, Executor] = {}

    def register_executor(self, action_type: ActionType, executor: Executor) -> None:
        self._executors[str(action_type)] = executor

    async def propose(
        self,
        proposal: ActionProposal,
        *,
        tenant_policy: dict[str, Any],
        buyer_reliability: Any | None = None,
    ) -> Action:
        """Create the action, then auto-execute when policy allows."""
        from app.core.models import Action

        decision = policy.decide(
            proposal.type,
            policy=tenant_policy,
            risk_level=proposal.risk_level,
            buyer_reliability=buyer_reliability,
            payload=proposal.payload,
        )
        requires = (
            proposal.requires_approval
            if proposal.requires_approval is not None
            else decision.requires_approval
        )

        action = Action(
            tenant_id=proposal.tenant_id,
            invoice_id=proposal.invoice_id,
            buyer_id=proposal.buyer_id,
            type=str(proposal.type),
            payload=proposal.payload,
            rationale=proposal.rationale,
            risk_level=str(decision.risk_level),
            requires_approval=requires,
            status=ActionStatus.PROPOSED.value,
            proposed_by=proposal.proposed_by,
        )
        self._session.add(action)
        await self._session.flush()
        await self._audit.log_action_decision(
            tenant_id=action.tenant_id,
            action_id=action.id,
            decision="proposed",
            actor=action.proposed_by,
            detail={"requires_approval": requires, "risk": action.risk_level},
        )

        if not requires:
            await self._execute(action, actor="system:auto")
        return action

    async def approve(self, action: Action, user: User) -> Action:
        self._require_role_for_risk(action, user)
        action.status = ActionStatus.APPROVED.value
        action.decided_by = user.id
        action.decided_at = _now()
        await self._session.flush()
        await self._audit.log_action_decision(
            tenant_id=action.tenant_id, action_id=action.id,
            decision="approved", actor=f"user:{user.id}",
        )
        await self._execute(action, actor=f"user:{user.id}")
        return action

    async def reject(self, action: Action, user: User, reason: str) -> Action:
        action.status = ActionStatus.REJECTED.value
        action.decided_by = user.id
        action.decided_at = _now()
        action.error = reason
        await self._session.flush()
        await self._audit.log_action_decision(
            tenant_id=action.tenant_id, action_id=action.id,
            decision="rejected", actor=f"user:{user.id}", detail={"reason": reason},
        )
        return action

    async def edit(
        self, action: Action, user: User, new_payload: dict[str, Any]
    ) -> Action:
        action.payload = new_payload
        action.status = ActionStatus.EDITED.value
        await self._session.flush()
        return await self.approve(action, user)

    async def _execute(self, action: Action, *, actor: str) -> Action:
        executor = self._executors.get(action.type)
        if executor is None:
            action.status = ActionStatus.FAILED.value
            action.error = f"no executor registered for {action.type}"
            await self._session.flush()
            await self._audit.log_action_executed(
                tenant_id=action.tenant_id, action_id=action.id, ok=False, actor=actor,
                detail={"error": action.error},
            )
            return action
        try:
            detail = await executor(self._session, action)
            action.status = ActionStatus.EXECUTED.value
            action.executed_at = _now()
            await self._session.flush()
            await self._audit.log_action_executed(
                tenant_id=action.tenant_id, action_id=action.id, ok=True, actor=actor,
                detail=detail,
            )
        except Exception as exc:
            action.status = ActionStatus.FAILED.value
            action.error = f"{type(exc).__name__}: {exc}"
            await self._session.flush()
            await self._audit.log_action_executed(
                tenant_id=action.tenant_id, action_id=action.id, ok=False, actor=actor,
                detail={"error": action.error},
            )
        return action

    @staticmethod
    def _require_role_for_risk(action: Action, user: User) -> None:
        is_high = action.risk_level == RiskLevel.HIGH.value
        if is_high and user.role != UserRole.APPROVER.value:
            raise PermissionError("High-risk actions require the 'approver' role.")


def _now():
    from app.core.clock import now

    return now()


__all__ = ["ApprovalGate", "Executor"]
