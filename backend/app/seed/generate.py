"""Synthetic data generator v1 (blueprint 10, Phase 1 scope).

Builds the demo tenant **Al Noor Interiors LLC** (a Dubai fit-out contractor):
15 buyers across three archetypes and ~200 invoices with deliberately planted
PINT AE defects (20) and PO/DN mismatches (15); the rest are clean. Messages,
promises and bank statements are added by later phases (v2/v3).

``build_dataset`` is pure and reproducible (``--seed``): it returns canonical
invoice dicts (ready to feed the Validator) plus a ground-truth map the tests
assert against. ``seed_database`` persists a dataset via an async session.
"""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

# --- Static reference data ----------------------------------------------

SUPPLIER: dict[str, Any] = {
    "name": "Al Noor Interiors LLC",
    "trn": "100123456700003",
    "tin": "0012345678",
    "address": {"city": "Dubai", "emirate": "Dubai"},
}

_BUYER_NAMES = [
    "Marina Towers FM LLC", "Emaar Hospitality Group", "DAMAC Facilities",
    "Al Futtaim Real Estate", "Nakheel Community Mgmt", "Meraas Leisure",
    "Dubai Holding Asset Mgmt", "Aldar Projects", "Majid Al Futtaim Retail",
    "Sobha Realty Interiors", "Deyaar Facilities", "Union Coop Fit-out",
    "GEMS Education Estates", "Jumeirah Group F&B", "RTA Facilities Dept",
]

_ITEMS = [
    "Gypsum partition installation", "Suspended ceiling works",
    "Joinery - reception desk", "Vinyl flooring supply & fit",
    "LED lighting fit-out", "Glass partition system",
    "Painting and finishing", "HVAC grille installation",
    "Carpet tiles supply & lay", "Signage fabrication",
    "Office furniture assembly", "Electrical second fix",
]

_ARCHETYPES = ("reliable", "slow_payer", "disputer")


@dataclass
class GroundTruth:
    invoice_id: str
    number: str
    kind: str  # clean | pint_defect | po_dn_mismatch
    expected_rule_ids: set[str] = field(default_factory=set)
    expected_mismatch_types: set[str] = field(default_factory=set)


@dataclass
class Dataset:
    supplier: dict[str, Any]
    buyers: list[dict[str, Any]]
    invoices: list[dict[str, Any]]
    docs_by_invoice: dict[str, list[dict[str, Any]]]
    known_tins: set[str]
    ground_truth: dict[str, GroundTruth]


# --- Line / invoice construction ----------------------------------------


def _clean_lines(rng: random.Random) -> list[dict[str, Any]]:
    n = rng.randint(1, 4)
    # Unique descriptions per invoice so PO/DN line matching is unambiguous
    # (two identical descriptions would make the fuzzy matcher pair the wrong
    # lines and invent qty/price mismatches on an otherwise clean invoice).
    descriptions = rng.sample(_ITEMS, n)
    lines = []
    for description in descriptions:
        qty = rng.randint(1, 40)
        unit_price = Decimal(rng.randrange(150, 8000, 25))
        line_total = (qty * unit_price).quantize(Decimal("0.01"))
        lines.append(
            {
                "description": description,
                "qty": qty,
                "unit_price": str(unit_price),
                "vat_rate": "5",
                "tax_category": "S",
                "line_total": str(line_total),
                "unit": "EA",
            }
        )
    return lines


def _totals(lines: list[dict[str, Any]]) -> tuple[Decimal, Decimal, Decimal]:
    subtotal = sum((Decimal(line["line_total"]) for line in lines), Decimal("0"))
    vat = (subtotal * Decimal("0.05")).quantize(Decimal("0.01"))
    total = (subtotal + vat).quantize(Decimal("0.01"))
    return subtotal.quantize(Decimal("0.01")), vat, total


def _base_invoice(
    rng: random.Random, number: str, buyer: dict[str, Any], issue: date
) -> dict[str, Any]:
    lines = _clean_lines(rng)
    subtotal, vat, total = _totals(lines)
    terms = buyer["payment_terms_days"]
    return {
        "id": str(uuid.uuid4()),
        "number": number,
        "issue_date": issue.isoformat(),
        "due_date": (issue + timedelta(days=terms)).isoformat(),
        "currency": "AED",
        "subtotal": str(subtotal),
        "vat_amount": str(vat),
        "total": str(total),
        "retention_amount": "0",
        "po_number": f"PO-{number.split('-')[-1]}",
        "dn_number": f"DN-{number.split('-')[-1]}",
        "lines": lines,
        "supplier": SUPPLIER,
        "buyer": {k: buyer[k] for k in ("name", "trn", "tin")},
        "buyer_id": buyer["id"],
    }


def _clean_docs(invoice: dict[str, Any]) -> list[dict[str, Any]]:
    """PO + DN that match the invoice exactly, plus a sign-off."""
    po_lines = [
        {
            "description": ln["description"],
            "qty": ln["qty"],
            "unit_price": ln["unit_price"],
        }
        for ln in invoice["lines"]
    ]
    dn_lines = [
        {"description": ln["description"], "qty": ln["qty"]}
        for ln in invoice["lines"]
    ]
    return [
        {"type": "po", "number": invoice["po_number"], "data": {"lines": po_lines}},
        {"type": "dn", "number": invoice["dn_number"], "data": {"lines": dn_lines}},
        {"type": "signoff", "number": f"SO-{invoice['number']}", "data": {}},
    ]


# --- Defect injectors (return the rule ids they should trip) -------------


def _inject_pint_defect(invoice: dict[str, Any], kind: str) -> set[str]:
    if kind == "AE-R-001":
        invoice["supplier"] = {**invoice["supplier"], "trn": ""}
    elif kind == "AE-R-002":
        invoice["supplier"] = {**invoice["supplier"], "tin": "123"}
    elif kind == "AE-R-003":
        invoice["buyer"] = {**invoice["buyer"], "name": ""}
    elif kind == "AE-R-004":
        invoice["number"] = ""
    elif kind == "AE-R-005":
        invoice["issue_date"] = "07/11/2026"
    elif kind == "AE-R-006":
        issue = date.fromisoformat(invoice["issue_date"])
        invoice["due_date"] = (issue - timedelta(days=5)).isoformat()
    elif kind == "AE-R-007":
        invoice["currency"] = "aed"
    elif kind == "AE-R-010":
        invoice["lines"][0]["tax_category"] = "X"
    elif kind == "AE-R-011":
        invoice["lines"][0]["tax_category"] = "S"
        invoice["lines"][0]["vat_rate"] = "0"
    elif kind == "AE-R-012":
        invoice["vat_amount"] = str(Decimal(invoice["vat_amount"]) + Decimal("50.00"))
        invoice["total"] = str(
            Decimal(invoice["subtotal"]) + Decimal(invoice["vat_amount"])
        )
    elif kind == "AE-R-013":
        invoice["total"] = str(Decimal(invoice["total"]) + Decimal("100.00"))
    elif kind == "AE-R-014":
        addr = {**invoice["supplier"]["address"], "emirate": ""}
        invoice["supplier"] = {**invoice["supplier"], "address": addr}
    return {kind}


def _inject_mismatch(
    invoice: dict[str, Any], docs: list[dict[str, Any]], kind: str
) -> tuple[list[dict[str, Any]], set[str]]:
    po = next(d for d in docs if d["type"] == "po")
    if kind == "qty":
        invoice["lines"][0]["qty"] = int(invoice["lines"][0]["qty"]) + 10
        # keep totals self-consistent so only the mismatch (not a PINT rule) trips
        _resync_totals(invoice)
        return docs, {"qty"}
    if kind == "price":
        po["data"]["lines"][0]["unit_price"] = str(
            Decimal(po["data"]["lines"][0]["unit_price"]) + Decimal("500")
        )
        return docs, {"price"}
    if kind == "missing_line":
        extra = {
            "description": "Unlisted extra works", "qty": 2, "unit_price": "900",
            "vat_rate": "5", "tax_category": "S", "line_total": "1800", "unit": "EA",
        }
        invoice["lines"].append(extra)
        _resync_totals(invoice)
        return docs, {"missing_line"}
    if kind == "no_po":
        return [d for d in docs if d["type"] != "po"], {"no_po"}
    if kind == "no_dn":
        return [d for d in docs if d["type"] != "dn"], {"no_dn"}
    if kind == "no_signoff":
        return [d for d in docs if d["type"] != "signoff"], {"no_signoff"}
    return docs, set()


def _resync_totals(invoice: dict[str, Any]) -> None:
    for ln in invoice["lines"]:
        ln["line_total"] = str(
            (Decimal(str(ln["qty"])) * Decimal(str(ln["unit_price"]))).quantize(
                Decimal("0.01")
            )
        )
    subtotal, vat, total = _totals(invoice["lines"])
    invoice["subtotal"], invoice["vat_amount"], invoice["total"] = (
        str(subtotal), str(vat), str(total),
    )


# --- Public builder ------------------------------------------------------

_PINT_DEFECT_CYCLE = [
    "AE-R-001", "AE-R-002", "AE-R-003", "AE-R-004", "AE-R-005", "AE-R-006",
    "AE-R-007", "AE-R-010", "AE-R-011", "AE-R-012", "AE-R-013", "AE-R-014",
]
_MISMATCH_CYCLE = ["qty", "price", "missing_line", "no_po", "no_dn", "no_signoff"]


def build_dataset(
    seed: int = 42, *, invoice_count: int = 200, buyer_count: int = 15
) -> Dataset:
    """Construct the full synthetic dataset, reproducibly."""
    rng = random.Random(seed)

    buyers: list[dict[str, Any]] = []
    for i in range(buyer_count):
        archetype = _ARCHETYPES[i % len(_ARCHETYPES)]
        terms = {"reliable": 30, "slow_payer": 60, "disputer": 45}[archetype]
        buyers.append(
            {
                "id": str(uuid.uuid4()),
                "name": _BUYER_NAMES[i % len(_BUYER_NAMES)],
                "trn": f"100{rng.randint(100000000000, 999999999999)}"[:15],
                "tin": f"{rng.randint(1000000000, 9999999999)}",
                "archetype": archetype,
                "payment_terms_days": terms,
            }
        )

    # Two buyers are deliberately NOT on the Peppol network (ASP rejects them).
    known_tins = {b["tin"] for b in buyers[:-2]}

    invoices: list[dict[str, Any]] = []
    docs_by_invoice: dict[str, list[dict[str, Any]]] = {}
    ground_truth: dict[str, GroundTruth] = {}

    start = date(2026, 1, 6)
    defect_slots = set(range(0, 20))            # first 20 → PINT defects
    mismatch_slots = set(range(20, 35))         # next 15 → PO/DN mismatches

    for n in range(invoice_count):
        buyer = buyers[rng.randrange(len(buyers))]
        number = f"INV-2026-{n + 1000}"
        issue = start + timedelta(days=rng.randint(0, 300))
        inv = _base_invoice(rng, number, buyer, issue)
        docs = _clean_docs(inv)

        if n in defect_slots:
            kind = _PINT_DEFECT_CYCLE[n % len(_PINT_DEFECT_CYCLE)]
            rules = _inject_pint_defect(inv, kind)
            gt = GroundTruth(inv["id"], number, "pint_defect", expected_rule_ids=rules)
        elif n in mismatch_slots:
            kind = _MISMATCH_CYCLE[(n - 20) % len(_MISMATCH_CYCLE)]
            docs, mtypes = _inject_mismatch(inv, docs, kind)
            gt = GroundTruth(
                inv["id"], number, "po_dn_mismatch", expected_mismatch_types=mtypes
            )
        else:
            gt = GroundTruth(inv["id"], number, "clean")

        invoices.append(inv)
        docs_by_invoice[inv["id"]] = docs
        ground_truth[inv["id"]] = gt

    return Dataset(
        supplier=SUPPLIER,
        buyers=buyers,
        invoices=invoices,
        docs_by_invoice=docs_by_invoice,
        known_tins=known_tins,
        ground_truth=ground_truth,
    )


async def seed_database(session: Any, seed: int = 42) -> Dataset:  # pragma: no cover
    """Persist a freshly built dataset. Runs under an async SQLAlchemy session.

    Not exercised by the offline suite (needs Postgres); it is the entry point
    behind ``make seed`` / ``POST /api/demo/scenario``.
    """
    from passlib.hash import bcrypt
    from sqlalchemy import select

    from app.core.models import Buyer, Invoice, SupportingDoc, Tenant, User
    from app.core.policy_defaults import DEFAULT_TENANT_POLICY

    data = build_dataset(seed)

    # Idempotent: if the demo tenant is already loaded, leave it untouched so
    # `make seed` can be re-run safely (use `make reset` to start from scratch).
    existing = await session.execute(
        select(Tenant.id).where(Tenant.name == SUPPLIER["name"])
    )
    if existing.first() is not None:
        return data

    tenant = Tenant(
        name=SUPPLIER["name"],
        trn=SUPPLIER["trn"],
        tin=SUPPLIER["tin"],
        policy=dict(DEFAULT_TENANT_POLICY),
    )
    session.add(tenant)
    await session.flush()

    session.add_all(
        [
            User(
                tenant_id=tenant.id, email="finance@alnoor.example", name="Finance User",
                role="finance_user", password_hash=bcrypt.hash("demo"),
            ),
            User(
                tenant_id=tenant.id, email="approver@alnoor.example", name="Approver",
                role="approver", password_hash=bcrypt.hash("demo"),
            ),
        ]
    )

    buyer_rows: dict[str, Any] = {}
    for b in data.buyers:
        row = Buyer(
            tenant_id=tenant.id, name=b["name"], trn=b["trn"], tin=b["tin"],
            preferred_language="en", payment_terms_days=b["payment_terms_days"],
        )
        session.add(row)
        await session.flush()
        buyer_rows[b["id"]] = row.id

    for inv in data.invoices:
        row = Invoice(
            tenant_id=tenant.id,
            buyer_id=buyer_rows[inv["buyer_id"]],
            number=inv["number"] or f"BLANK-{inv['id'][:8]}",
            issue_date=_safe_date(inv["issue_date"]),
            due_date=_safe_date(inv["due_date"]),
            currency="AED",
            subtotal=Decimal(inv["subtotal"]),
            vat_amount=Decimal(inv["vat_amount"]),
            total=Decimal(inv["total"]),
            po_number=inv.get("po_number"),
            dn_number=inv.get("dn_number"),
            lines=inv["lines"],
        )
        session.add(row)
        await session.flush()
        for doc in data.docs_by_invoice[inv["id"]]:
            session.add(
                SupportingDoc(
                    tenant_id=tenant.id, invoice_id=row.id, type=doc["type"],
                    number=doc.get("number"), data=doc.get("data"), source="seed",
                )
            )

    await session.commit()
    return data


def _safe_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return date(2026, 1, 6)


def _main() -> None:  # pragma: no cover - CLI entry behind `make seed`
    """``python -m app.seed.generate --seed 42`` loads the demo tenant."""
    import argparse
    import asyncio

    parser = argparse.ArgumentParser(description="Load the synthetic CashCycle tenant.")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    async def _run() -> None:
        from app.db import SessionLocal

        async with SessionLocal() as session:
            data = await seed_database(session, seed=args.seed)
        print(
            f"Seeded tenant '{data.supplier['name']}': "
            f"{len(data.buyers)} buyers, {len(data.invoices)} invoices "
            f"(seed={args.seed})."
        )

    asyncio.run(_run())


if __name__ == "__main__":
    _main()


__all__ = ["SUPPLIER", "Dataset", "GroundTruth", "build_dataset", "seed_database"]
