"""Bank / reconciliation API (blueprint 11).

* ``POST /api/bank/statements`` — ingest a statement (CSV text or JSON rows) and
  immediately reconcile it.
* ``GET  /api/bank/lines``       — list bank lines (optionally by match status).
* ``POST /api/bank/reconcile``   — reconcile all currently unmatched lines.

Confident full/retention matches auto-apply (invoice → PAID); everything else is
left for review in the Approvals inbox.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import bank as bank_adapter
from app.api._tenant import get_tenant_id
from app.db import get_session
from app.orchestrator.service import (
    ingest_statement,
    reconcile_tenant,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/bank", tags=["bank"])


class BankLineIn(BaseModel):
    txn_date: date
    amount: Decimal
    reference: str | None = None
    counterparty: str | None = None
    currency: str = "AED"
    value_date: date | None = None


class StatementIn(BaseModel):
    filename: str = "statement.csv"
    source_type: str = "csv"
    csv_text: str | None = None
    lines: list[BankLineIn] = Field(default_factory=list)
    column_map: dict[str, str] | None = None


class ReconcileSummary(BaseModel):
    statement_id: uuid.UUID | None = None
    lines_ingested: int = 0
    matched: int = 0
    review: int = 0
    unmatched: int = 0


class BankLineOut(BaseModel):
    id: uuid.UUID
    txn_date: str
    amount: str
    reference: str | None
    counterparty: str | None
    currency: str
    match_status: str


def _lines_from_request(body: StatementIn) -> list[dict[str, Any]]:
    if body.csv_text:
        parsed = bank_adapter.ingest_csv(body.csv_text, body.column_map)
        return parsed.lines
    out: list[dict[str, Any]] = []
    for line in body.lines:
        out.append(
            {
                "txn_date": line.txn_date, "value_date": line.value_date,
                "amount": line.amount, "reference": line.reference,
                "counterparty": line.counterparty, "currency": line.currency,
                "raw": line.model_dump(mode="json"),
            }
        )
    return out


@router.post("/statements", response_model=ReconcileSummary)
async def create_statement(
    body: StatementIn,
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> ReconcileSummary:
    lines = _lines_from_request(body)
    if not lines:
        raise HTTPException(status_code=400, detail="No valid bank lines to ingest.")
    try:
        statement_id, count = await ingest_statement(
            session, tenant_id, filename=body.filename,
            source_type=body.source_type, lines=lines,
            meta={"column_map": body.column_map} if body.column_map else None,
        )
        summary = await reconcile_tenant(session, tenant_id, statement_id=statement_id)
        await session.commit()
    except (InvalidOperation, ValueError) as exc:
        await session.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        await session.rollback()
        logger.exception("statement ingest/reconcile failed")
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return ReconcileSummary(statement_id=statement_id, lines_ingested=count, **summary)


@router.post("/reconcile", response_model=ReconcileSummary)
async def reconcile(
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> ReconcileSummary:
    try:
        summary = await reconcile_tenant(session, tenant_id)
        await session.commit()
    except Exception as exc:
        await session.rollback()
        logger.exception("reconcile failed")
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return ReconcileSummary(**summary)


@router.get("/lines", response_model=list[BankLineOut])
async def list_lines(
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
    match_status: str | None = Query(default=None),
    limit: int = Query(default=100, le=500),
) -> list[BankLineOut]:
    from app.core.models import BankLine

    stmt = (
        select(BankLine)
        .where(BankLine.tenant_id == tenant_id)
        .order_by(BankLine.txn_date)
        .limit(limit)
    )
    if match_status:
        stmt = stmt.where(BankLine.match_status == match_status)
    rows = await session.execute(stmt)
    return [
        BankLineOut(
            id=bl.id, txn_date=bl.txn_date.isoformat(), amount=str(bl.amount),
            reference=bl.reference, counterparty=bl.counterparty_raw,
            currency=bl.currency, match_status=bl.match_status,
        )
        for bl in rows.scalars().all()
    ]


__all__ = ["router"]
