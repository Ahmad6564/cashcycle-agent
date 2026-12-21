"""One-command demo scenario for the Create AI Agents Championship.

Loads a reliable, repeatable snapshot of the CashCycle world and, optionally,
drives one invoice all the way through the autonomous lifecycle so the judges
see every agent fire.

Usage::

    python -m app.seed.demo_scenario --reset         # wipe + reseed
    python -m app.seed.demo_scenario --walk          # drive the live story
    python -m app.seed.demo_scenario --reset --walk  # both

The scenario is intentionally deterministic: same seed, same outcomes, every
time. No manual DB inserts, no hand-crafted rows.
"""

from __future__ import annotations

import argparse
import asyncio
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select, update

from app.core.events import EventType
from app.core.models import (
    Action,
    AuditEvent,
    BankLine,
    BankStatement,
    Buyer,
    Event,
    Invoice,
    KpiSnapshot,
    Match,
    Message,
    Promise,
    SupportingDoc,
    Tenant,
    User,
)
from app.db import SessionLocal
from app.orchestrator.service import (
    get_default_tenant_id,
    ingest_statement,
    process_event,
    reconcile_tenant,
    run_chase_sweep,
    run_escalation_sweep,
    submit_documents,
)
from app.seed.generate import SUPPLIER, seed_database

# Per-buyer AP contact emails used by the chase adapter.
_BUYER_CONTACTS: dict[str, str] = {
    "Marina Towers FM LLC": "ap@marinatowersfm.ae",
    "Emaar Hospitality Group": "accounts.payable@emaar-hg.ae",
    "DAMAC Facilities": "ap@damacfm.ae",
    "Al Futtaim Real Estate": "finance.ap@alfuttaim.ae",
    "Nakheel Community Mgmt": "ap@nakheel-cm.ae",
    "Meraas Leisure": "ap@meraas-leisure.ae",
    "Dubai Holding Asset Mgmt": "ap@dhamgt.ae",
    "Aldar Projects": "ap@aldarprojects.ae",
    "Majid Al Futtaim Retail": "ap@maf-retail.ae",
    "Sobha Realty Interiors": "ap@sobharealty.ae",
    "Deyaar Facilities": "ap@deyaarfm.ae",
    "Union Coop Fit-out": "ap@unioncoop.ae",
    "GEMS Education Estates": "ap@gems-education.ae",
    "Jumeirah Group F&B": "ap@jumeirah-fnb.ae",
    "RTA Facilities Dept": "ap@rta.gov.ae",
}


async def reset(session: Any) -> None:
    """Wipe every tenant row and all dependent data. Idempotent.

    Uses direct ``DELETE`` so the next seed sees a pristine DB. Order matters:
    children before parents (FK ``ON DELETE CASCADE`` covers most, but being
    explicit keeps the script independent of schema drift).
    """
    # Child → parent delete order
    for model in (
        AuditEvent, Event, Match, BankLine, BankStatement, KpiSnapshot,
        Message, Promise, Action, SupportingDoc, Invoice,
        Buyer, User, Tenant,
    ):
        await session.execute(delete(model))
    await session.commit()


async def patch_buyer_contacts(session: Any, tenant_id: uuid.UUID) -> int:
    """Give each demo buyer an AP email so chases have a real recipient."""
    rows = await session.execute(
        select(Buyer).where(Buyer.tenant_id == tenant_id)
    )
    touched = 0
    for buyer in rows.scalars().all():
        email = _BUYER_CONTACTS.get(buyer.name)
        if email and buyer.contact_email != email:
            await session.execute(
                update(Buyer).where(Buyer.id == buyer.id).values(contact_email=email)
            )
            touched += 1
    await session.commit()
    return touched


async def setup(seed: int = 42) -> tuple[uuid.UUID, int, int]:
    """Reset + seed + patch contacts. Returns (tenant_id, buyers, invoices)."""
    async with SessionLocal() as session:
        await reset(session)
        data = await seed_database(session, seed=seed)
        tenant_id = await get_default_tenant_id(session)
        assert tenant_id is not None, "seed failed to create a tenant"
        touched = await patch_buyer_contacts(session, tenant_id)
        print(
            f"seeded {SUPPLIER['name']!r}: "
            f"{len(data.buyers)} buyers ({touched} with AP emails), "
            f"{len(data.invoices)} invoices (seed={seed})"
        )
        return tenant_id, len(data.buyers), len(data.invoices)


async def walk() -> None:
    """Drive one invoice all the way: VALIDATE → DOCS → SEND → CHASE → PAY.

    Picks a seeded VALIDATION_FAILED invoice (missing PO), supplies the PO,
    advances the clock, approves chases, records a buyer promise, ingests a
    matching bank line, then fires one escalation sweep so judges see the
    overdue-arm firing too. Every step runs through the public service APIs
    — no model hacks.
    """
    from app.core import clock
    from app.orchestrator.service import decide_action

    async with SessionLocal() as session:
        tenant_id = await get_default_tenant_id(session)
        if tenant_id is None:
            raise SystemExit("No tenant found. Run with --reset first.")

        # ── 1. Pick a clean invoice that still needs validating ─────────
        inv = await _pick_invoice(session, tenant_id)
        buyer_name = await _buyer_name(session, inv.buyer_id)
        print(f"\n▶  invoice {inv.number} — buyer {buyer_name}")

        # ── 2. Validator cascade ────────────────────────────────────────
        print("   1/8  validate …", end=" ", flush=True)
        await process_event(
            session, tenant_id, EventType.INVOICE_VALIDATE_REQUESTED,
            {"invoice_id": str(inv.id)},
        )
        await session.commit()
        inv = await session.get(Invoice, inv.id)
        await session.refresh(inv)
        print(inv.state)

        # ── 3. If it failed, supply the missing docs ────────────────────
        if inv.state == "VALIDATION_FAILED":
            print("   2/8  supply missing PO/DN …", end=" ", flush=True)
            await submit_documents(
                session, tenant_id, inv.id,
                [
                    {"type": "po", "number": inv.po_number,
                     "data": {"lines": [dict(line) for line in inv.lines]}},
                    {"type": "dn", "number": inv.dn_number,
                     "data": {"lines": [{"description": line["description"],
                                         "qty": line["qty"]} for line in inv.lines]}},
                    {"type": "signoff", "number": None, "data": {}},
                ],
            )
            await session.commit()
            inv = await session.get(Invoice, inv.id)
            await session.refresh(inv)
            print(inv.state)
        else:
            print("   2/8  (no docs needed, already clean)")

        # ── 4. Advance clock to trigger chase cadence ───────────────────
        print("   3/8  advance clock 40 days …", end=" ", flush=True)
        clock.advance(tenant_id, days=40)
        print(f"today → {clock.today(tenant_id).isoformat()}")

        # ── 5. Run chase sweep ──────────────────────────────────────────
        print("   4/8  chase sweep …", end=" ", flush=True)
        fired = await run_chase_sweep(session, tenant_id)
        await session.commit()
        print(f"{fired} chase(s) proposed")

        # ── 6. Approve any proposed chase for this invoice ──────────────
        chase = await _one_pending_chase(session, tenant_id, inv.id)
        if chase is not None:
            print("   5/8  approve chase …", end=" ", flush=True)
            await decide_action(session, tenant_id, chase.id, approve=True)
            print("done")
        else:
            print("   5/8  (no chase to approve)")

        # ── 7. Buyer replies with a promise ────────────────────────────
        print("   6/8  inbound promise …", end=" ", flush=True)
        await process_event(
            session, tenant_id, EventType.MESSAGE_INBOUND,
            {
                "invoice_id": str(inv.id),
                "intent": "promise",
                "extracted": {"promised_date": (clock.today(tenant_id)
                                                + timedelta(days=7)).isoformat()},
            },
        )
        await session.commit()
        inv = await session.get(Invoice, inv.id)
        await session.refresh(inv)
        print(inv.state)

        # ── 8. Bank statement arrives → PAID ──────────────────────────
        print("   7/8  ingest bank payment …", end=" ", flush=True)
        await ingest_statement(
            session, tenant_id, filename="demo.csv", source_type="csv",
            lines=[{
                "txn_date": clock.today(tenant_id) + timedelta(days=5),
                "amount": inv.total,
                "reference": f"Payment {inv.number}",
                "counterparty": await _buyer_name(session, inv.buyer_id),
                "currency": "AED", "raw": {},
            }],
        )
        summary = await reconcile_tenant(session, tenant_id)
        await session.commit()
        inv = await session.get(Invoice, inv.id)
        await session.refresh(inv)
        print(f"matched={summary['matched']}  state={inv.state}")

        # ── 9. One more sweep so judges see escalation fire somewhere ──
        print("   8/8  escalation sweep for the rest of the book …", end=" ", flush=True)
        clock.advance(tenant_id, days=45)
        escalated = await run_escalation_sweep(session, tenant_id)
        await session.commit()
        print(f"{escalated} invoice(s) escalated")

        print("\n✔  demo walk complete — open http://localhost:5173 to review.")


async def _pick_invoice(session: Any, tenant_id: uuid.UUID) -> Invoice:
    """Pick a DRAFT invoice whose PO is deliberately missing from the seed.

    Those are the ones the Doc Collector is designed for: validation will fail
    with a ``no_po`` mismatch, the operator supplies the PO, and the invoice
    re-validates all the way through to SENT. Falls back to any DRAFT invoice
    if the seed shape ever changes.
    """
    sub = (
        select(SupportingDoc.invoice_id)
        .where(SupportingDoc.tenant_id == tenant_id, SupportingDoc.type == "po")
    )
    rows = await session.execute(
        select(Invoice)
        .where(
            Invoice.tenant_id == tenant_id,
            Invoice.state == "DRAFT",
            Invoice.po_number.isnot(None),
            Invoice.number.like("INV-%"),
            Invoice.id.notin_(sub),
        )
        .order_by(Invoice.number)
        .limit(1)
    )
    row = rows.scalar_one_or_none()
    if row is not None:
        return row
    # Fallback: first DRAFT invoice with a readable number.
    rows = await session.execute(
        select(Invoice).where(
            Invoice.tenant_id == tenant_id,
            Invoice.state == "DRAFT",
            Invoice.number.like("INV-%"),
        ).order_by(Invoice.number).limit(1)
    )
    row = rows.scalar_one_or_none()
    if row is None:
        raise SystemExit("No DRAFT invoice to walk. Re-run with --reset.")
    return row


async def _buyer_name(session: Any, buyer_id: uuid.UUID) -> str:
    buyer = await session.get(Buyer, buyer_id)
    return buyer.name if buyer else "<unknown>"


async def _one_pending_chase(
    session: Any, tenant_id: uuid.UUID, invoice_id: uuid.UUID,
):
    rows = await session.execute(
        select(Action).where(
            Action.tenant_id == tenant_id,
            Action.invoice_id == invoice_id,
            Action.type == "send_chase",
            Action.status == "proposed",
        ).order_by(Action.created_at.desc()).limit(1)
    )
    return rows.scalar_one_or_none()


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="CashCycle championship demo")
    p.add_argument("--reset", action="store_true", help="Wipe the DB and reseed.")
    p.add_argument("--walk", action="store_true",
                   help="Drive one invoice through the full lifecycle.")
    p.add_argument("--seed", type=int, default=42,
                   help="Deterministic seed for the dataset (default 42).")
    return p.parse_args()


def main() -> None:  # pragma: no cover
    args = _parse_args()
    if not (args.reset or args.walk):
        print("Nothing to do. Pass --reset and/or --walk.")
        return
    async def _run() -> None:
        if args.reset:
            print("── reset + seed ───────────────────────────────")
            await setup(seed=args.seed)
        if args.walk:
            print("\n── demo walk ──────────────────────────────────")
            # Sign that we also want Decimal passed to Pydantic
            _ = Decimal, date  # imports retained in case of future extension
            await walk()
    asyncio.run(_run())


if __name__ == "__main__":  # pragma: no cover
    main()


__all__ = ["main", "reset", "setup", "walk"]
