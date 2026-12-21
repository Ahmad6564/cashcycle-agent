"""Deterministic AR reporting metrics (blueprint 5.7, 9).

Pure functions over plain ``ReportInvoice`` rows — no database, no LLM, no
clock. Every figure the Reporter publishes is computed here so it can be unit
tested to the cent. The LLM only ever writes prose about these numbers; it never
produces them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

#: Reliability assumed when a buyer has no score yet (0-100).
DEFAULT_RELIABILITY = Decimal("75")
FORECAST_WEEKS = 13
DSO_PERIOD_DAYS = 90
_CENT = Decimal("0.01")


@dataclass
class ReportInvoice:
    id: Any
    number: str
    buyer_id: Any
    buyer_name: str
    buyer_reliability: Decimal | None
    issue_date: date
    due_date: date
    expected_payment_date: date | None
    total: Decimal
    paid_amount: Decimal
    short_amount: Decimal
    state: str
    last_payment_date: date | None = None

    @property
    def outstanding(self) -> Decimal:
        return (self.total - self.paid_amount).quantize(_CENT)

    def days_overdue(self, today: date) -> int:
        return (today - self.due_date).days


def _q(value: Decimal) -> Decimal:
    return value.quantize(_CENT)


def _reliability(inv: ReportInvoice) -> Decimal:
    if inv.buyer_reliability is None:
        return DEFAULT_RELIABILITY
    return max(Decimal("0"), min(Decimal("100"), inv.buyer_reliability))


def _open(invoices: list[ReportInvoice]) -> list[ReportInvoice]:
    return [i for i in invoices if i.outstanding > 0]


# --- Aging (blueprint 9) -------------------------------------------------
def aging_buckets(invoices: list[ReportInvoice], today: date) -> dict[str, str]:
    """Outstanding receivables bucketed by days overdue."""
    buckets = {"current": Decimal("0"), "1-30": Decimal("0"), "31-60": Decimal("0"),
               "61-90": Decimal("0"), "90+": Decimal("0")}
    for inv in _open(invoices):
        d = inv.days_overdue(today)
        if d <= 0:
            key = "current"
        elif d <= 30:
            key = "1-30"
        elif d <= 60:
            key = "31-60"
        elif d <= 90:
            key = "61-90"
        else:
            key = "90+"
        buckets[key] += inv.outstanding
    out = {k: str(_q(v)) for k, v in buckets.items()}
    out["total"] = str(_q(sum(buckets.values(), Decimal("0"))))
    return out


# --- AR KPIs (blueprint 9) ----------------------------------------------
def ar_kpis(
    invoices: list[ReportInvoice], today: date, *, period_days: int = DSO_PERIOD_DAYS
) -> dict[str, Any]:
    total_billed = sum((i.total for i in invoices), Decimal("0"))
    total_collected = sum((i.paid_amount for i in invoices), Decimal("0"))
    outstanding = sum((i.outstanding for i in _open(invoices)), Decimal("0"))
    overdue = sum(
        (i.outstanding for i in _open(invoices) if i.days_overdue(today) > 0),
        Decimal("0"),
    )

    period_start = today - timedelta(days=period_days)
    credit_sales = sum(
        (i.total for i in invoices if i.issue_date > period_start), Decimal("0")
    )
    dso = (
        _q(outstanding / credit_sales * period_days)
        if credit_sales > 0
        else None
    )
    collection_rate = (
        _q(total_collected / total_billed * 100) if total_billed > 0 else None
    )

    # Average days late over invoices with a known payment date.
    lates = [
        max(0, (i.last_payment_date - i.due_date).days)
        for i in invoices
        if i.last_payment_date is not None
    ]
    avg_days_late = round(sum(lates) / len(lates), 1) if lates else None

    return {
        "total_billed": str(_q(total_billed)),
        "total_collected": str(_q(total_collected)),
        "total_outstanding": str(_q(outstanding)),
        "overdue_outstanding": str(_q(overdue)),
        "current_outstanding": str(_q(outstanding - overdue)),
        "dso_days": str(dso) if dso is not None else None,
        "collection_rate_pct": (
            str(collection_rate) if collection_rate is not None else None
        ),
        "avg_days_late": avg_days_late,
        "open_invoice_count": len(_open(invoices)),
        "overdue_invoice_count": sum(
            1 for i in _open(invoices) if i.days_overdue(today) > 0
        ),
    }


# --- 13-week cash forecast (blueprint 5.7) ------------------------------
def cash_forecast(
    invoices: list[ReportInvoice], today: date, *, weeks: int = FORECAST_WEEKS
) -> list[dict[str, Any]]:
    """Reliability-weighted expected collections per week for the next N weeks."""
    rows = [
        {"week": w, "week_start": (today + timedelta(days=7 * w)).isoformat(),
         "expected": Decimal("0"), "weighted": Decimal("0")}
        for w in range(weeks)
    ]
    for inv in _open(invoices):
        pay_date = inv.expected_payment_date or inv.due_date
        offset_weeks = (pay_date - today).days // 7
        idx = min(max(offset_weeks, 0), weeks - 1)  # overdue/early -> week 0
        rows[idx]["expected"] += inv.outstanding
        rows[idx]["weighted"] += inv.outstanding * _reliability(inv) / Decimal("100")
    return [
        {"week": r["week"], "week_start": r["week_start"],
         "expected": str(_q(r["expected"])), "weighted": str(_q(r["weighted"]))}
        for r in rows
    ]


# --- Buyer performance (blueprint 5.7) ----------------------------------
def buyer_performance(
    invoices: list[ReportInvoice], today: date
) -> list[dict[str, Any]]:
    by_buyer: dict[Any, dict[str, Any]] = {}
    for inv in invoices:
        b = by_buyer.setdefault(
            inv.buyer_id,
            {"buyer_id": str(inv.buyer_id), "buyer_name": inv.buyer_name,
             "reliability": None, "billed": Decimal("0"), "collected": Decimal("0"),
             "outstanding": Decimal("0"), "overdue": Decimal("0"),
             "invoice_count": 0, "lates": []},
        )
        b["reliability"] = (
            str(inv.buyer_reliability) if inv.buyer_reliability is not None else None
        )
        b["billed"] += inv.total
        b["collected"] += inv.paid_amount
        b["invoice_count"] += 1
        if inv.outstanding > 0:
            b["outstanding"] += inv.outstanding
            if inv.days_overdue(today) > 0:
                b["overdue"] += inv.outstanding
        if inv.last_payment_date is not None:
            b["lates"].append(max(0, (inv.last_payment_date - inv.due_date).days))

    result = []
    for b in by_buyer.values():
        lates = b.pop("lates")
        b["avg_days_late"] = round(sum(lates) / len(lates), 1) if lates else None
        for key in ("billed", "collected", "outstanding", "overdue"):
            b[key] = str(_q(b[key]))
        result.append(b)
    result.sort(key=lambda r: Decimal(r["outstanding"]), reverse=True)
    return result


__all__ = [
    "DEFAULT_RELIABILITY",
    "FORECAST_WEEKS",
    "ReportInvoice",
    "aging_buckets",
    "ar_kpis",
    "buyer_performance",
    "cash_forecast",
]
