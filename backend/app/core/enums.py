"""Domain enumerations.

Stored in the database as short strings rather than native PostgreSQL enum
types: the deterministic state machine (blueprint hard rule 1) is the single
authority on legal transitions, and string columns let rule/vocabulary changes
ship as data rather than as a migration (hard rule 6).
"""

from __future__ import annotations

from enum import StrEnum


class InvoiceState(StrEnum):
    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    SENT = "SENT"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    REJECTED_BY_BUYER = "REJECTED_BY_BUYER"
    CHASING = "CHASING"
    PROMISED = "PROMISED"
    DISPUTED = "DISPUTED"
    PARTIALLY_PAID = "PARTIALLY_PAID"
    ESCALATED = "ESCALATED"
    PAID = "PAID"
    WRITTEN_OFF = "WRITTEN_OFF"


#: States in which an invoice is still being worked (not terminal).
ACTIVE_INVOICE_STATES: frozenset[str] = frozenset(
    {
        InvoiceState.SENT,
        InvoiceState.ACKNOWLEDGED,
        InvoiceState.CHASING,
        InvoiceState.PROMISED,
        InvoiceState.PARTIALLY_PAID,
        InvoiceState.DISPUTED,
        InvoiceState.ESCALATED,
    }
)

TERMINAL_INVOICE_STATES: frozenset[str] = frozenset(
    {InvoiceState.PAID, InvoiceState.WRITTEN_OFF}
)


class UserRole(StrEnum):
    FINANCE_USER = "finance_user"
    APPROVER = "approver"


class Language(StrEnum):
    EN = "en"
    AR = "ar"


class AspStatus(StrEnum):
    NOT_SENT = "not_sent"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class SupportingDocType(StrEnum):
    PO = "po"
    DN = "dn"
    SIGNOFF = "signoff"
    CONTRACT = "contract"
    OTHER = "other"


class DocSource(StrEnum):
    SEED = "seed"
    UPLOAD = "upload"
    COLLECTED = "collected"


class MessageDirection(StrEnum):
    OUTBOUND = "outbound"
    INBOUND = "inbound"
    INTERNAL = "internal"


class MessageChannel(StrEnum):
    EMAIL = "email"
    WHATSAPP = "whatsapp"
    PORTAL = "portal"


class MessageIntent(StrEnum):
    PROMISE = "promise"
    DISPUTE = "dispute"
    QUERY = "query"
    PAID_CLAIM = "paid_claim"
    ACK = "ack"
    OOO = "ooo"
    UNKNOWN = "unknown"


class PromiseStatus(StrEnum):
    OPEN = "open"
    KEPT = "kept"
    BROKEN = "broken"


class BankLineMatchStatus(StrEnum):
    UNMATCHED = "unmatched"
    MATCHED = "matched"
    NEEDS_REVIEW = "needs_review"


class MatchMethod(StrEnum):
    EXACT_REF = "exact_ref"
    AMOUNT_DATE = "amount_date"
    LLM = "llm"
    MANUAL = "manual"


class MatchType(StrEnum):
    FULL = "full"
    PARTIAL = "partial"
    SHORT = "short"
    RETENTION = "retention"
    OVERPAY = "overpay"
    DUPLICATE = "duplicate"


class ActionType(StrEnum):
    SEND_CHASE = "send_chase"
    SEND_INTERNAL_REQUEST = "send_internal_request"
    SEND_ESCALATION_OFFER = "send_escalation_offer"
    SEND_FINANCING_REFERRAL = "send_financing_referral"
    FILE_CLAIM_DRAFT = "file_claim_draft"
    APPLY_MATCH = "apply_match"
    RESEND_INVOICE = "resend_invoice"
    UPDATE_AP_PROFILE = "update_ap_profile"


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ActionStatus(StrEnum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"
    EDITED = "edited"
    EXECUTED = "executed"
    FAILED = "failed"


class EventStatus(StrEnum):
    PENDING = "pending"
    PROCESSED = "processed"
    FAILED = "failed"
    SKIPPED = "skipped"


class AuditKind(StrEnum):
    LLM_CALL = "llm_call"
    STATE_TRANSITION = "state_transition"
    ACTION_DECISION = "action_decision"
    ACTION_EXECUTED = "action_executed"
    DATA_ACCESS = "data_access"


class StatementSource(StrEnum):
    CSV = "csv"
    PDF = "pdf"
