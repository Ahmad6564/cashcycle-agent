"""UBL 2.1 Invoice builder for PINT AE (blueprint 5.1 step 1).

Produces a UBL Invoice document from the canonical invoice dict. The output is
what the Schematron runner validates; when the Python fallback is used the XML
is still generated and stored on the invoice (``pint_ae_xml``) so the artefact
is real and inspectable in the demo.

Only the elements the fallback rules and a basic PINT AE profile exercise are
emitted; this is not a complete UBL serialiser.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from lxml import etree

CUSTOMIZATION_ID = "urn:peppol:pint:billing-1@ae-1"
PROFILE_ID = "urn:peppol:bis:billing"

_NSMAP = {
    None: "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}
_CAC = _NSMAP["cac"]
_CBC = _NSMAP["cbc"]


def _sub(parent: etree._Element, tag: str, text: str | None = None, **attrib: str):
    el = etree.SubElement(parent, tag, attrib)
    if text is not None:
        el.text = str(text)
    return el


def build_ubl(invoice: dict[str, Any]) -> str:
    """Serialise ``invoice`` to a UBL 2.1 Invoice XML string."""
    supplier = invoice.get("supplier") or {}
    buyer = invoice.get("buyer") or {}
    address = supplier.get("address") or {}
    currency = invoice.get("currency") or "AED"

    root = etree.Element("Invoice", nsmap=_NSMAP)
    _sub(root, f"{{{_CBC}}}CustomizationID", CUSTOMIZATION_ID)
    _sub(root, f"{{{_CBC}}}ProfileID", PROFILE_ID)
    _sub(root, f"{{{_CBC}}}ID", invoice.get("number") or "")
    _sub(root, f"{{{_CBC}}}IssueDate", invoice.get("issue_date") or "")
    if invoice.get("due_date"):
        _sub(root, f"{{{_CBC}}}DueDate", invoice.get("due_date"))
    _sub(root, f"{{{_CBC}}}InvoiceTypeCode", "380")
    _sub(root, f"{{{_CBC}}}DocumentCurrencyCode", currency)
    if invoice.get("po_number"):
        order_ref = _sub(root, f"{{{_CAC}}}OrderReference")
        _sub(order_ref, f"{{{_CBC}}}ID", invoice["po_number"])

    # Supplier party
    asp = _sub(root, f"{{{_CAC}}}AccountingSupplierParty")
    sp = _sub(asp, f"{{{_CAC}}}Party")
    sp_name = _sub(sp, f"{{{_CAC}}}PartyName")
    _sub(sp_name, f"{{{_CBC}}}Name", supplier.get("name") or "")
    sp_addr = _sub(sp, f"{{{_CAC}}}PostalAddress")
    _sub(sp_addr, f"{{{_CBC}}}CityName", address.get("city") or "")
    _sub(sp_addr, f"{{{_CBC}}}CountrySubentity", address.get("emirate") or "")
    sp_country = _sub(sp_addr, f"{{{_CAC}}}Country")
    _sub(sp_country, f"{{{_CBC}}}IdentificationCode", "AE")
    sp_tax = _sub(sp, f"{{{_CAC}}}PartyTaxScheme")
    _sub(sp_tax, f"{{{_CBC}}}CompanyID", supplier.get("trn") or "")
    sp_scheme = _sub(sp_tax, f"{{{_CAC}}}TaxScheme")
    _sub(sp_scheme, f"{{{_CBC}}}ID", "VAT")
    sp_legal = _sub(sp, f"{{{_CAC}}}PartyLegalEntity")
    _sub(sp_legal, f"{{{_CBC}}}RegistrationName", supplier.get("name") or "")
    _sub(sp_legal, f"{{{_CBC}}}CompanyID", supplier.get("tin") or "")

    # Buyer party
    acp = _sub(root, f"{{{_CAC}}}AccountingCustomerParty")
    bp = _sub(acp, f"{{{_CAC}}}Party")
    bp_name = _sub(bp, f"{{{_CAC}}}PartyName")
    _sub(bp_name, f"{{{_CBC}}}Name", buyer.get("name") or "")
    if buyer.get("trn"):
        bp_tax = _sub(bp, f"{{{_CAC}}}PartyTaxScheme")
        _sub(bp_tax, f"{{{_CBC}}}CompanyID", buyer.get("trn"))
        bp_scheme = _sub(bp_tax, f"{{{_CAC}}}TaxScheme")
        _sub(bp_scheme, f"{{{_CBC}}}ID", "VAT")

    # Monetary totals
    tax_total = _sub(root, f"{{{_CAC}}}TaxTotal")
    _sub(
        tax_total, f"{{{_CBC}}}TaxAmount", str(invoice.get("vat_amount") or 0),
        currencyID=currency,
    )
    totals = _sub(root, f"{{{_CAC}}}LegalMonetaryTotal")
    _sub(
        totals, f"{{{_CBC}}}LineExtensionAmount", str(invoice.get("subtotal") or 0),
        currencyID=currency,
    )
    _sub(
        totals, f"{{{_CBC}}}TaxExclusiveAmount", str(invoice.get("subtotal") or 0),
        currencyID=currency,
    )
    _sub(
        totals, f"{{{_CBC}}}TaxInclusiveAmount", str(invoice.get("total") or 0),
        currencyID=currency,
    )
    _sub(
        totals, f"{{{_CBC}}}PayableAmount", str(invoice.get("total") or 0),
        currencyID=currency,
    )

    # Lines
    for i, line in enumerate(invoice.get("lines") or [], start=1):
        il = _sub(root, f"{{{_CAC}}}InvoiceLine")
        _sub(il, f"{{{_CBC}}}ID", str(i))
        _sub(
            il, f"{{{_CBC}}}InvoicedQuantity", str(line.get("qty") or 0),
            unitCode=str(line.get("unit") or "EA"),
        )
        _sub(
            il, f"{{{_CBC}}}LineExtensionAmount", str(line.get("line_total") or 0),
            currencyID=currency,
        )
        item = _sub(il, f"{{{_CAC}}}Item")
        _sub(item, f"{{{_CBC}}}Name", line.get("description") or "")
        item_tax = _sub(item, f"{{{_CAC}}}ClassifiedTaxCategory")
        _sub(item_tax, f"{{{_CBC}}}ID", str(line.get("tax_category") or ""))
        _sub(item_tax, f"{{{_CBC}}}Percent", str(line.get("vat_rate") or 0))
        tscheme = _sub(item_tax, f"{{{_CAC}}}TaxScheme")
        _sub(tscheme, f"{{{_CBC}}}ID", "VAT")
        price = _sub(il, f"{{{_CAC}}}Price")
        _sub(
            price, f"{{{_CBC}}}PriceAmount", str(line.get("unit_price") or 0),
            currencyID=currency,
        )

    return etree.tostring(
        root, pretty_print=True, xml_declaration=True, encoding="UTF-8"
    ).decode("utf-8")


def _d(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal("0")


__all__ = ["CUSTOMIZATION_ID", "PROFILE_ID", "build_ubl"]
