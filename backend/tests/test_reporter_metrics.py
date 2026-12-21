"""Reporter metrics (blueprint 5.7/9). Pure, deterministic, no database/LLM."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from app.agents.reporter import ReporterAgent
from app.agents.reporter.metrics import (
    ReportInvoice,
    aging_buckets,
    ar_kpis,
    buyer_performance,
    cash_forecast,
)

TODAY = date(2026, 6, 1)


def _inv(total, paid, due, *, exp=None, rel=None, state="sent", last_pay=None,
         name="Marina", issue=date(2026, 5, 1), bid="b1") -> ReportInvoice:
    return ReportInvoice(
        id=uuid.uuid4(), number="INV", buyer_id=bid, buyer_name=name,
        buyer_reliability=(Decimal(rel) if rel else None), issue_date=issue,
        due_date=due, expected_payment_date=exp, total=Decimal(total),
        paid_amount=Decimal(paid), short_amount=Decimal("0"), state=state,
        last_payment_date=last_pay,
    )


def _dataset() -> list[ReportInvoice]:
    return [
        # current (not yet due), reliability 80
        _inv("10000", "0", date(2026, 6, 15), exp=date(2026, 6, 15), rel="80"),
        # 31 days overdue, reliability 50
        _inv("5000", "0", date(2026, 5, 1), exp=date(2026, 5, 1), rel="50"),
        # 151 days overdue, reliability 20
        _inv("3000", "0", date(2026, 1, 1), rel="20"),
        # paid 9 days late
        _inv("8000", "8000", date(2026, 4, 1), state="paid", last_pay=date(2026, 4, 10)),
    ]


def test_aging_buckets() -> None:
    aging = aging_buckets(_dataset(), TODAY)
    assert aging == {
        "current": "10000.00", "1-30": "0.00", "31-60": "5000.00",
        "61-90": "0.00", "90+": "3000.00", "total": "18000.00",
    }


def test_ar_kpis_dso_collection_and_late() -> None:
    k = ar_kpis(_dataset(), TODAY)
    assert k["total_outstanding"] == "18000.00"
    assert k["overdue_outstanding"] == "8000.00"
    assert k["dso_days"] == "62.31"            # 18000 / 26000 * 90
    assert k["collection_rate_pct"] == "30.77"  # 8000 / 26000
    assert k["avg_days_late"] == 9.0
    assert k["overdue_invoice_count"] == 2


def test_forecast_is_reliability_weighted() -> None:
    weeks = cash_forecast(_dataset(), TODAY)
    assert len(weeks) == 13
    # Overdue invoices land in week 0: 5000*0.5 + 3000*0.2 = 3100
    assert weeks[0]["expected"] == "8000.00" and weeks[0]["weighted"] == "3100.00"
    # Due 2026-06-15 is 14 days out -> week 2: 10000 * 0.8
    assert weeks[2]["expected"] == "10000.00" and weeks[2]["weighted"] == "8000.00"


def test_buyer_performance_aggregates_and_sorts() -> None:
    perf = buyer_performance(_dataset(), TODAY)
    assert len(perf) == 1
    b = perf[0]
    assert b["outstanding"] == "18000.00" and b["billed"] == "26000.00"
    assert b["collected"] == "8000.00" and b["avg_days_late"] == 9.0
    assert b["invoice_count"] == 4


def test_empty_portfolio_is_safe() -> None:
    k = ar_kpis([], TODAY)
    assert k["total_outstanding"] == "0.00"
    assert k["dso_days"] is None and k["collection_rate_pct"] is None
    assert aging_buckets([], TODAY)["total"] == "0.00"


async def test_narrative_is_deterministic_without_llm() -> None:
    report = await ReporterAgent().build(_dataset(), TODAY)
    assert "18000.00" in report["narrative"]
    assert report["kpis"]["total_outstanding"] == "18000.00"
