"""Simulated ASP gateway (blueprint 8). No database."""

from __future__ import annotations

from app.adapters.asp_gateway import SimulatedAspGateway
from app.seed.generate import build_dataset


def _clean_known_invoice(data) -> dict:
    for inv in data.invoices:
        gt = data.ground_truth[inv["id"]]
        if gt.kind == "clean" and inv["buyer"]["tin"] in data.known_tins:
            return inv
    raise AssertionError("no clean on-network invoice")


def test_clean_invoice_to_known_buyer_is_accepted() -> None:
    data = build_dataset(42)
    asp = SimulatedAspGateway(directory=data.known_tins)
    result = asp.submit_sync(_clean_known_invoice(data))
    assert result.status == "accepted" and result.reasons == []


def test_defective_invoice_is_rejected_with_rule_reasons() -> None:
    data = build_dataset(42)
    asp = SimulatedAspGateway(directory=data.known_tins)
    defect = next(
        inv for inv in data.invoices
        if data.ground_truth[inv["id"]].kind == "pint_defect"
    )
    result = asp.submit_sync(defect)
    assert result.status == "rejected" and result.reasons


def test_buyer_not_on_network_is_rejected() -> None:
    data = build_dataset(42)
    asp = SimulatedAspGateway(directory=data.known_tins)
    off = next(inv for inv in data.invoices if inv["buyer"]["tin"] not in data.known_tins)
    result = asp.submit_sync(off)
    assert result.status == "rejected"
    assert any("PEPPOL-DIR" in r for r in result.reasons)
