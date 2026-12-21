"""Bank statement ingestion (blueprint 8).

Parses a bank statement into normalised line dicts the Reconciler can consume.
CSV is the primary path (configurable column map); a PDF path uses pdfplumber
when available. Parsing is defensive — bad rows are skipped and reported rather
than aborting the whole import.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

#: Maps our canonical fields to the columns found in a CSV.
DEFAULT_COLUMN_MAP = {
    "txn_date": "date",
    "value_date": "value_date",
    "amount": "amount",
    "reference": "reference",
    "counterparty": "counterparty",
    "currency": "currency",
}


@dataclass
class ParsedStatement:
    lines: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    value = value.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y"):
        try:
            from datetime import datetime

            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def _parse_amount(value: str | None) -> Decimal | None:
    if value is None:
        return None
    cleaned = str(value).replace(",", "").replace("AED", "").strip()
    if not cleaned:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def ingest_csv(text: str, column_map: dict[str, str] | None = None) -> ParsedStatement:
    """Parse CSV text into normalised lines using ``column_map`` (header → field)."""
    cmap = {**DEFAULT_COLUMN_MAP, **(column_map or {})}
    result = ParsedStatement()
    reader = csv.DictReader(io.StringIO(text))
    for raw in reader:
        norm = {k.strip().lower(): v for k, v in raw.items() if k}
        amount = _parse_amount(norm.get(cmap["amount"].lower()))
        txn_date = _parse_date(norm.get(cmap["txn_date"].lower()))
        if amount is None or txn_date is None:
            result.skipped.append(raw)
            continue
        result.lines.append(
            {
                "txn_date": txn_date,
                "value_date": _parse_date(norm.get(cmap["value_date"].lower())),
                "amount": amount,
                "reference": norm.get(cmap["reference"].lower()),
                "counterparty": norm.get(cmap["counterparty"].lower()),
                "currency": (norm.get(cmap["currency"].lower()) or "AED").strip().upper(),
                "raw": raw,
            }
        )
    return result


def ingest_pdf(path: str) -> ParsedStatement:  # pragma: no cover - optional path
    """Best-effort PDF table extraction via pdfplumber."""
    result = ParsedStatement()
    try:
        import pdfplumber
    except ImportError:
        return result
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables() or []:
                if not table or len(table) < 2:
                    continue
                header = [str(c or "").strip() for c in table[0]]
                body = "\n".join(
                    ",".join(str(c or "") for c in row) for row in table[1:]
                )
                csv_text = ",".join(header) + "\n" + body
                parsed = ingest_csv(csv_text)
                result.lines.extend(parsed.lines)
                result.skipped.extend(parsed.skipped)
    return result


__all__ = ["DEFAULT_COLUMN_MAP", "ParsedStatement", "ingest_csv", "ingest_pdf"]
