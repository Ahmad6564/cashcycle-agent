"""PII masking (blueprint 7). No database required."""

from __future__ import annotations

from app.core.pii import PiiMasker, assert_clean, find_pii


def test_masks_email_phone_iban_eid_and_names_reversibly() -> None:
    masker = PiiMasker(["Ahmed Al Rashid", "Sara"])
    original = (
        "Email ahmed@acme.ae, call +971 50 123 4567, Ahmed Al Rashid and Sara, "
        "IBAN AE070331234567890123456, EID 784-1990-1234567-1"
    )
    result = masker.mask(original)

    assert find_pii(result.text) == []  # no raw email/phone/iban/eid remains
    assert "Ahmed Al Rashid" not in result.text
    assert "Sara" not in result.text
    assert result.unmask() == original  # perfectly reversible


def test_same_value_reuses_one_token() -> None:
    masker = PiiMasker([])
    result = masker.mask("ping a@b.ae then a@b.ae again")
    assert result.text.count("<<EMAIL_1>>") == 2
    assert len(result.mapping) == 1


def test_company_names_and_invoice_numbers_are_not_masked() -> None:
    masker = PiiMasker([])
    text = "Invoice INV-2026-1000 for Emaar Hospitality Group"
    assert masker.mask(text).text == text


def test_assert_clean_raises_on_raw_pii() -> None:
    try:
        assert_clean("reach me at x@y.ae")
    except AssertionError:
        return
    raise AssertionError("assert_clean should have flagged the email")
