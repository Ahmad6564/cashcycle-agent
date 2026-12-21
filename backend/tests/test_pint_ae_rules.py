"""PINT AE fallback rules + UBL build (blueprint 5.1). No database."""

from __future__ import annotations

from app.agents.validator.ubl_builder import CUSTOMIZATION_ID, build_ubl
from app.rules.pint_ae import check
from app.seed.generate import build_dataset


def _clean_invoice() -> dict:
    data = build_dataset(7)
    for inv in data.invoices:
        if data.ground_truth[inv["id"]].kind == "clean":
            return inv
    raise AssertionError("no clean invoice in dataset")


def test_clean_invoice_has_no_findings() -> None:
    assert check(_clean_invoice()) == []


def test_each_planted_pint_defect_trips_its_rule() -> None:
    data = build_dataset(42)
    checked = 0
    for inv in data.invoices:
        gt = data.ground_truth[inv["id"]]
        if gt.kind != "pint_defect":
            continue
        checked += 1
        found = {f.rule_id for f in check(inv)}
        assert gt.expected_rule_ids <= found, (gt.number, gt.expected_rule_ids, found)
    assert checked == 20


def test_ubl_build_includes_pint_ae_customization_id() -> None:
    xml = build_ubl(_clean_invoice())
    assert CUSTOMIZATION_ID in xml
    assert "<cbc:ID>" in xml and "InvoiceLine" in xml
