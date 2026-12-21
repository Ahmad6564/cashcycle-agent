"""End-to-end reporting against a REAL Postgres (blueprint 5.7).

Seed a small portfolio (open, overdue and a reconciled paid invoice), build the
report, and assert the deterministic figures plus a persisted KPI snapshot.
Skipped without Postgres; rolls back.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings
from app.core.enums import InvoiceState
from app.core.policy_defaults import DEFAULT_TENANT_POLICY
from app.db import _async_url
from app.orchestrator.service import build_report
from app.seed.generate import SUPPLIER

pytestmark = pytest.mark.integration

TODAY = date(2026, 6, 1)


@pytest_asyncio.fixture
async def session() -> AsyncSession:
    engine = create_async_engine(_async_url(get_settings().database_url))
    try:
        from app.core.models import Base

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    except Exception as exc:  # pragma: no cover
        await engine.dispose()
        pytest.skip(f"Postgres not reachable: {exc}")
    maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with maker() as s:
        try:
            yield s
        finally:
            await s.rollback()
    await engine.dispose()


async def _portfolio(session: AsyncSession):
    from app.core.models import (
        BankLine,
        BankStatement,
        Buyer,
        Invoice,
        Match,
        Tenant,
    )

    tenant = Tenant(
        name=f"Rep {uuid.uuid4()}", trn=SUPPLIER["trn"], tin=SUPPLIER["tin"],
        policy=dict(DEFAULT_TENANT_POLICY),
    )
    session.add(tenant)
    await session.flush()
    buyer = Buyer(
        tenant_id=tenant.id, name="Marina Towers", trn="100222333444555",
        tin="1112223334", payment_terms_days=30, reliability_score=Decimal("80"),
    )
    session.add(buyer)
    await session.flush()

    def mk(total, paid, due, state, exp=None):
        return Invoice(
            tenant_id=tenant.id, buyer_id=buyer.id, number=f"R-{uuid.uuid4().hex[:8]}",
            issue_date=date(2026, 5, 1), due_date=due, expected_payment_date=exp,
            currency="AED", subtotal=Decimal(total), vat_amount=Decimal("0"),
            total=Decimal(total), paid_amount=Decimal(paid), state=state, lines=[],
        )

    current = mk(
        "10000", "0", date(2026, 6, 15), InvoiceState.SENT.value, date(2026, 6, 15)
    )
    overdue = mk(
        "5000", "0", date(2026, 5, 1), InvoiceState.CHASING.value, date(2026, 5, 1)
    )
    paid = mk("8000", "8000", date(2026, 4, 1), InvoiceState.PAID.value)
    session.add_all([current, overdue, paid])
    await session.flush()

    # Give the paid invoice a reconciled payment dated 9 days after due.
    stmt = BankStatement(tenant_id=tenant.id, filename="apr.csv", source_type="csv")
    session.add(stmt)
    await session.flush()
    line = BankLine(
        tenant_id=tenant.id, statement_id=stmt.id, txn_date=date(2026, 4, 10),
        amount=Decimal("8000"), currency="AED", match_status="matched",
    )
    session.add(line)
    await session.flush()
    session.add(
        Match(
            tenant_id=tenant.id, bank_line_id=line.id, invoice_id=paid.id,
            amount_applied=Decimal("8000"), confidence=Decimal("0.98"),
            method="exact_ref", match_type="full",
        )
    )
    await session.flush()
    return tenant.id


async def test_report_figures_and_snapshot_persist(session: AsyncSession) -> None:
    from app.core.models import KpiSnapshot

    tenant_id = await _portfolio(session)
    report = await build_report(session, tenant_id, today=TODAY, persist=True)

    k = report["kpis"]
    assert k["total_outstanding"] == "15000.00"       # 10000 + 5000
    assert k["overdue_outstanding"] == "5000.00"      # the CHASING invoice
    assert k["collection_rate_pct"] == "34.78"        # 8000 / 23000
    assert k["avg_days_late"] == 9.0                  # from the reconciled payment

    aging = report["aging"]
    assert aging["current"] == "10000.00" and aging["31-60"] == "5000.00"
    assert aging["total"] == "15000.00"

    # Forecast weighting uses buyer reliability (80%).
    weeks = report["forecast_13w"]
    assert weeks[0]["expected"] == "5000.00"          # overdue -> week 0
    assert weeks[0]["weighted"] == "4000.00"          # 5000 * 0.8

    assert report["narrative"] and "15000.00" in report["narrative"]

    snap_count = await session.execute(
        select(func.count()).select_from(KpiSnapshot).where(
            KpiSnapshot.tenant_id == tenant_id, KpiSnapshot.series == "current"
        )
    )
    assert snap_count.scalar() == 1


async def test_snapshot_is_idempotent_per_day(session: AsyncSession) -> None:
    from app.core.models import KpiSnapshot

    tenant_id = await _portfolio(session)
    await build_report(session, tenant_id, today=TODAY, persist=True)
    await build_report(session, tenant_id, today=TODAY, persist=True)
    count = await session.execute(
        select(func.count()).select_from(KpiSnapshot).where(
            KpiSnapshot.tenant_id == tenant_id
        )
    )
    assert count.scalar() == 1  # same day updates, not duplicates
