"""SQLAlchemy models.

Importing this package registers every table on `Base.metadata`, which is what
Alembic's `env.py` and the model tests rely on.
"""

from app.core.models.banking import BankLine, BankStatement, Match
from app.core.models.base import (
    Base,
    TenantScopedMixin,
    TimestampMixin,
    UUIDPKMixin,
)
from app.core.models.comms import Message, Promise
from app.core.models.invoices import Invoice, SupportingDoc
from app.core.models.ops import Action, AuditEvent, Event, KpiSnapshot
from app.core.models.parties import Buyer
from app.core.models.tenancy import Tenant, User

#: Tables required by blueprint 3.1 (plus `bank_statements`, see banking.py).
EXPECTED_TABLES: frozenset[str] = frozenset(
    {
        "tenants",
        "users",
        "buyers",
        "invoices",
        "supporting_docs",
        "messages",
        "promises",
        "bank_statements",
        "bank_lines",
        "matches",
        "actions",
        "events",
        "audit_events",
        "kpi_snapshots",
    }
)

__all__ = [
    "EXPECTED_TABLES",
    "Action",
    "AuditEvent",
    "BankLine",
    "BankStatement",
    "Base",
    "Buyer",
    "Event",
    "Invoice",
    "KpiSnapshot",
    "Match",
    "Message",
    "Promise",
    "SupportingDoc",
    "Tenant",
    "TenantScopedMixin",
    "TimestampMixin",
    "UUIDPKMixin",
    "User",
]
