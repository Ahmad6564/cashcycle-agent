"""The initial migration must create exactly what the models declare.

Run offline against the Postgres dialect, so no database is needed: Alembic
renders the DDL and we compare it to `Base.metadata`. This is the Phase 0
stand-in for "migration applies cleanly"; applying it for real happens in
`docker compose up` (`make migrate`).
"""

from __future__ import annotations

import io
import re
from pathlib import Path

from alembic import command
from alembic.config import Config

from app.core.models import Base

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _render_sql() -> str:
    buffer = io.StringIO()
    cfg = Config(str(BACKEND_ROOT / "alembic.ini"), output_buffer=buffer, stdout=buffer)
    cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
    command.upgrade(cfg, "head", sql=True)
    return buffer.getvalue()


def test_migration_renders_offline() -> None:
    sql = _render_sql()
    assert "CREATE TABLE" in sql
    assert "0001_initial" in sql


def test_migration_creates_every_model_table() -> None:
    sql = _render_sql()
    created = set(re.findall(r"CREATE TABLE (\w+)", sql)) - {"alembic_version"}
    assert created == set(Base.metadata.tables)


def test_migration_creates_tables_before_their_foreign_keys() -> None:
    """Creation order must satisfy FK dependencies, or the upgrade fails."""
    sql = _render_sql()
    order = [t for t in re.findall(r"CREATE TABLE (\w+)", sql) if t != "alembic_version"]
    position = {name: i for i, name in enumerate(order)}
    for name, table in Base.metadata.tables.items():
        for fk in table.foreign_keys:
            target = fk.column.table.name
            if target == name:
                continue
            assert position[target] < position[name], f"{name} created before {target}"


def test_downgrade_drops_every_table() -> None:
    migration = (BACKEND_ROOT / "alembic" / "versions" / "0001_initial.py").read_text(
        encoding="utf-8"
    )
    dropped = set(re.findall(r"""op\.drop_table\(["'](\w+)["']\)""", migration))
    assert dropped == set(Base.metadata.tables)


def test_jsonb_columns_render_as_jsonb() -> None:
    sql = _render_sql()
    assert "policy JSONB NOT NULL" in sql
    assert "details JSONB NOT NULL" in sql
