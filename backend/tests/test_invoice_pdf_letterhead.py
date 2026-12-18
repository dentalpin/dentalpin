"""Invoice PDF header: letterhead for presentation, profile for fiscal data."""

from types import SimpleNamespace as N

from app.core.pdf_letterhead import letterhead_logo_html, letterhead_overrides
from app.modules.billing.pdf import InvoicePDFService

LABELS = {"tax_id": "Tax ID"}


def _clinic(letterhead=None):
    return N(
        name="Synthetic Clinic",
        legal_name="Synthetic Owner",
        tax_id="X0000000",
        address={"street": "1 Fiscal Street", "city": "Testville"},
        phone="000",
        email="clinic@example.test",
        settings={"documents": {"letterhead": letterhead}} if letterhead is not None else {},
    )


def test_header_without_letterhead_uses_the_profile():
    header = InvoicePDFService._issuer_header(_clinic(), LABELS)
    assert header["name"] == "Synthetic Clinic"
    assert "1 Fiscal Street" in header["details"]
    assert "Synthetic Owner" in header["details"]
    assert "Tax ID: X0000000" in header["details"]
    assert header["logo_html"] == ""


def test_letterhead_changes_presentation_but_not_fiscal_identity():
    header = InvoicePDFService._issuer_header(
        _clinic(
            {
                "name": "Brand Name",
                "address": "Somewhere Else 9",
                "phone": "111",
                "logo": "data:image/png;base64,AAAA",
            }
        ),
        LABELS,
    )
    assert header["name"] == "Brand Name"
    assert "111" in header["details"]
    # The registered address and tax id an invoice must show stay put.
    assert "1 Fiscal Street" in header["details"]
    assert "Somewhere Else 9" not in header["details"]
    assert "Tax ID: X0000000" in header["details"]
    assert 'src="data:image/png;base64,AAAA"' in header["logo_html"]


def test_letterhead_brand_keeps_the_legal_name_on_the_invoice():
    clinic = _clinic({"name": "Brand Name"})
    clinic.legal_name = None  # the clinic name is the legal name
    header = InvoicePDFService._issuer_header(clinic, LABELS)
    assert header["name"] == "Brand Name"
    assert "Synthetic Clinic" in header["details"]


def test_overrides_ignore_blank_and_non_string_values():
    clinic = _clinic({"name": "  ", "phone": None, "email": "a@example.test"})
    assert letterhead_overrides(clinic) == {"email": "a@example.test"}
    assert letterhead_overrides(N(settings=None)) == {}


def test_remote_logo_is_not_rendered():
    assert letterhead_logo_html({"logo": "https://example.test/logo.png"}) == ""
