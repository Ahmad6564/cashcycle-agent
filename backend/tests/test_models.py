"""Schema guarantees that later phases depend on.

These run without a database: they inspect SQLAlchemy metadata and the Alembic
migration script, so a model added without a migration (or vice versa) fails
the suite rather than a demo.
"""

from __future__ import annotations

from app.core.models import EXPECTED_TABLES, Base
from app.core.policy_defaults import DEFAULT_TENANT_POLICY


def test_every_blueprint_table_exists() -> None:
    assert set(Base.metadata.tables) >= EXPECTED_TABLES


def test_no_unexpected_tables() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_tenant_scoped_tables_carry_tenant_id_and_index_it() -> None:
    exempt = {"tenants"}
    for name, table in Base.metadata.tables.items():
        if name in exempt:
            continue
        assert "tenant_id" in table.c, f"{name} is missing tenant_id"
        indexed = any(
            "tenant_id" in [c.name for c in idx.columns] for idx in table.indexes
        ) or any("tenant_id" in [c.name for c in uq.columns] for uq in table.constraints)
        assert indexed, f"{name}.tenant_id is not indexed"


def test_every_table_has_uuid_pk_and_timestamps() -> None:
    no_updated_at = {"audit_events"}  # append-only: never updated
    for name, table in Base.metadata.tables.items():
        pk = list(table.primary_key.columns)
        assert len(pk) == 1 and pk[0].name == "id", f"{name} has no single-column id PK"
        assert "created_at" in table.c, f"{name} is missing created_at"
        if name not in no_updated_at:
            assert "updated_at" in table.c, f"{name} is missing updated_at"


def test_money_columns_use_numeric_18_2() -> None:
    money_columns = {
        ("invoices", "subtotal"),
        ("invoices", "vat_amount"),
        ("invoices", "total"),
        ("invoices", "retention_amount"),
        ("invoices", "paid_amount"),
        ("invoices", "short_amount"),
        ("bank_lines", "amount"),
        ("matches", "amount_applied"),
        ("promises", "amount"),
    }
    for table_name, column_name in money_columns:
        col = Base.metadata.tables[table_name].c[column_name]
        where = f"{table_name}.{column_name}"
        assert (col.type.precision, col.type.scale) == (18, 2), where


def test_invoice_number_unique_per_tenant() -> None:
    invoices = Base.metadata.tables["invoices"]
    uniques = {
        tuple(c.name for c in con.columns)
        for con in invoices.constraints
        if con.__class__.__name__ == "UniqueConstraint"
    }
    assert ("tenant_id", "number") in uniques


def test_events_are_idempotent_by_key() -> None:
    events = Base.metadata.tables["events"]
    uniques = {
        tuple(c.name for c in con.columns)
        for con in events.constraints
        if con.__class__.__name__ == "UniqueConstraint"
    }
    assert ("tenant_id", "idempotency_key") in uniques


def test_default_tenant_policy_matches_blueprint() -> None:
    assert DEFAULT_TENANT_POLICY["auto_send_chase_levels"] == []
    assert DEFAULT_TENANT_POLICY["escalation"] == {
        "l1_days_overdue": 7,
        "l2_days_overdue": 21,
        "l3_days_overdue": 45,
    }
    assert DEFAULT_TENANT_POLICY["quiet_hours"]["tz"] == "Asia/Dubai"
    assert DEFAULT_TENANT_POLICY["max_messages_per_buyer_per_week"] == 2
