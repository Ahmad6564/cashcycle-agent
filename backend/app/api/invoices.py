"""Invoice API (blueprint 11) — the runtime loop's entry points.

Exposes enough to drive and observe the Validator loop:

* ``POST /api/invoices``             — create an invoice (DRAFT → validated)
* ``GET  /api/invoices``             — list invoices (optionally by state)
* ``GET  /api/invoices/{id}``        — one invoice with its validation result
* ``POST /api/invoices/{id}/validate`` — run the agent loop and return the result
* ``POST /api/invoices/{id}/documents`` — attach collected PO/DN/sign-off docs

The validate/documents POSTs publish ``invoice.validate_requested`` (and
``docs.collected`` for documents) and let the orchestrator cascade: validate →
(pass) submit to ASP → SENT, or (fail) → VALIDATION_FAILED. Each response
reflects the final persisted state.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api._tenant import get_tenant_id
from app.db import get_session
from app.orchestrator.service import (
    create_invoice,
    submit_documents,
    validate_invoice,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/invoices", tags=["invoices"])


class SupportingDocIn(BaseModel):
    type: str
    number: str | None = None
    data: dict[str, Any] | None = None


class DocumentsIn(BaseModel):
    documents: list[SupportingDocIn]


class InvoiceLineIn(BaseModel):
    """One line on an invoice. ``tax_category`` is the UAE PINT category code
    (S=standard, Z=zero-rated, E=exempt, O=out-of-scope, R=reverse charge)."""

    model_config = {"extra": "allow"}  # keep seeded fields like unit, item_code

    description: str
    qty: Decimal
    unit_price: Decimal
    vat_rate: Decimal = Decimal("5")
    tax_category: str = "S"
    line_total: Decimal


class InvoiceIn(BaseModel):
    buyer_id: uuid.UUID
    number: str = Field(min_length=1, max_length=64)
    issue_date: date
    due_date: date
    currency: str = Field(default="AED", min_length=3, max_length=3)
    subtotal: Decimal
    vat_amount: Decimal
    total: Decimal
    retention_amount: Decimal = Decimal("0")
    po_number: str | None = None
    dn_number: str | None = None
    lines: list[InvoiceLineIn] = Field(min_length=1)
    supporting_docs: list[SupportingDocIn] = Field(default_factory=list)
    validate_now: bool = True


class InvoiceSummary(BaseModel):
    id: uuid.UUID
    number: str
    buyer_name: str
    state: str
    asp_status: str
    total: str
    currency: str
    due_date: str


class InvoiceDetail(InvoiceSummary):
    subtotal: str
    vat_amount: str
    escalation_level: int
    pint_ae_version: str | None
    validation_result: dict[str, Any] | None
    asp_response: dict[str, Any] | None
    lines: list[dict[str, Any]]


def _summary(inv: Any, buyer_name: str) -> InvoiceSummary:
    return InvoiceSummary(
        id=inv.id,
        number=inv.number,
        buyer_name=buyer_name,
        state=inv.state,
        asp_status=inv.asp_status,
        total=str(inv.total),
        currency=inv.currency,
        due_date=inv.due_date.isoformat() if inv.due_date else "",
    )


@router.get("", response_model=list[InvoiceSummary])
async def list_invoices(
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
    state: str | None = Query(default=None),
    limit: int = Query(default=50, le=200),
) -> list[InvoiceSummary]:
    from app.core.models import Buyer, Invoice

    stmt = (
        select(Invoice, Buyer.name)
        .join(Buyer, Buyer.id == Invoice.buyer_id)
        .where(Invoice.tenant_id == tenant_id)
        .order_by(Invoice.number)
        .limit(limit)
    )
    if state:
        stmt = stmt.where(Invoice.state == state)
    rows = await session.execute(stmt)
    return [_summary(inv, name) for inv, name in rows.all()]


async def _load_detail(
    session: AsyncSession, tenant_id: uuid.UUID, invoice_id: uuid.UUID,
) -> InvoiceDetail:
    from app.core.models import Buyer, Invoice

    inv = await session.get(Invoice, invoice_id)
    if inv is None or inv.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    buyer = await session.get(Buyer, inv.buyer_id)
    return InvoiceDetail(
        **_summary(inv, buyer.name if buyer else "").model_dump(),
        subtotal=str(inv.subtotal),
        vat_amount=str(inv.vat_amount),
        escalation_level=inv.escalation_level,
        pint_ae_version=inv.pint_ae_version,
        validation_result=inv.validation_result,
        asp_response=inv.asp_response,
        lines=inv.lines,
    )


@router.post("", response_model=InvoiceDetail, status_code=201)
async def create(
    body: InvoiceIn,
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> InvoiceDetail:
    """Create a DRAFT invoice from an API payload.

    When ``validate_now`` is true (the default) the orchestrator cascade runs
    in the same request and the response reflects the final persisted state
    (``SENT`` on a clean invoice, ``VALIDATION_FAILED`` otherwise). Supplying
    ``supporting_docs`` inline lets a clean invoice reach ``SENT`` in one call.
    """
    try:
        # Lines + supporting-doc data are JSONB columns, so Decimals must be
        # stringified before insert. Dates are parsed back in create_invoice.
        invoice_id = await create_invoice(
            session, tenant_id,
            payload=body.model_dump(mode="json"),
            validate_now=body.validate_now,
        )
        await session.commit()
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        await session.rollback()
        logger.exception("invoice creation failed")
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return await _load_detail(session, tenant_id, invoice_id)


@router.get("/{invoice_id}", response_model=InvoiceDetail)
async def get_invoice(
    invoice_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> InvoiceDetail:
    return await _load_detail(session, tenant_id, invoice_id)


@router.post("/{invoice_id}/validate", response_model=InvoiceDetail)
async def validate(
    invoice_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> InvoiceDetail:
    from app.core.models import Invoice

    inv = await session.get(Invoice, invoice_id)
    if inv is None or inv.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Invoice not found.")

    try:
        await validate_invoice(session, tenant_id, invoice_id)
        await session.commit()
    except Exception as exc:  # surface as 502, never a half-applied transaction
        await session.rollback()
        logger.exception("validation failed for invoice %s", invoice_id)
        raise HTTPException(
            status_code=502, detail=f"Validation could not complete: {exc}"
        ) from exc

    return await _load_detail(session, tenant_id, invoice_id)


@router.post("/{invoice_id}/documents", response_model=InvoiceDetail)
async def add_documents(
    invoice_id: uuid.UUID,
    body: DocumentsIn,
    session: AsyncSession = Depends(get_session),
    tenant_id: uuid.UUID = Depends(get_tenant_id),
) -> InvoiceDetail:
    """Attach collected documents (PO/DN/sign-off) and re-run validation."""
    from app.core.models import Invoice

    inv = await session.get(Invoice, invoice_id)
    if inv is None or inv.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    if not body.documents:
        raise HTTPException(status_code=400, detail="No documents provided.")

    try:
        await submit_documents(
            session, tenant_id, invoice_id,
            [d.model_dump(mode="json") for d in body.documents],
        )
        await session.commit()
    except Exception as exc:
        await session.rollback()
        logger.exception("document submission failed for invoice %s", invoice_id)
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return await _load_detail(session, tenant_id, invoice_id)


__all__ = ["router"]
