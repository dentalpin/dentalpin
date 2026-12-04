"""A medical certificate's PDF prints the period it covers (#1411)."""

from types import SimpleNamespace as N
from uuid import uuid4

import pytest

from app.modules.documents.pdf import DocumentPDFService
from app.modules.documents.schemas import DocumentCreate


def _clinic():
    return N(
        name="Example Dental Clinic",
        address=None,
        phone="",
        email="",
        tax_id="",
        settings={},
        timezone="UTC",
    )


def _patient():
    return N(first_name="Fictional", last_name="Patient", id="TEST-1", date_of_birth=None)


def _certificate_html(content: dict, locale: str) -> str:
    # Store the content exactly as POST /documents does.
    stored = DocumentCreate(
        patient_id=uuid4(),
        document_type="medical_certificate",
        title="Sick leave",
        content=content,
    ).content
    document = N(document_type="medical_certificate", title="Sick leave", content=stored)
    return DocumentPDFService._generate_html(document, _clinic(), _patient(), locale, "Dr")


@pytest.mark.parametrize(
    ("locale", "from_label", "until_label", "start", "end"),
    [
        ("en", "Valid from", "Valid until", "03/12/2026", "07/12/2026"),
        ("es", "Válido desde", "Válido hasta", "03/12/2026", "07/12/2026"),
        ("hu", "Érvényesség kezdete", "Érvényesség vége", "2026. 12. 03.", "2026. 12. 07."),
        ("de", "Gültig ab", "Gültig bis", "03.12.2026", "07.12.2026"),
    ],
)
def test_validity_period_is_printed_in_the_pdf_locale(
    locale, from_label, until_label, start, end
) -> None:
    html = _certificate_html(
        {
            "diagnosis": "Extraction 38",
            "description": "Rest",
            "valid_from": "2026-12-03",
            "valid_until": "2026-12-07",
        },
        locale,
    )
    assert from_label in html
    assert until_label in html
    assert start in html
    assert end in html
    assert "2026-12-07" not in html


def test_unset_validity_prints_no_caption() -> None:
    html = _certificate_html({"diagnosis": "Extraction 38", "valid_from": ""}, "en")
    assert "Valid from" not in html
    assert "Valid until" not in html


def test_only_one_end_set_prints_that_end() -> None:
    html = _certificate_html({"valid_until": "2026-12-07"}, "en")
    assert "Valid from" not in html
    assert "Valid until" in html
    assert "07/12/2026" in html


def test_unparsable_value_from_patch_is_printed_verbatim_and_escaped() -> None:
    # PATCH /documents does not validate content, so a stored value may not be ISO.
    document = N(
        document_type="medical_certificate",
        title="Sick leave",
        content={"valid_from": "next <Monday>", "valid_until": ""},
    )
    html = DocumentPDFService._generate_html(document, _clinic(), _patient(), "en", "Dr")
    assert "next &lt;Monday&gt;" in html
    assert "Valid until" not in html
