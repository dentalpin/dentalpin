"""Document PDFs identify the patient by their ID document, not the UUID (#1650).

The patient block printed ``ID <patient UUID>`` under a hard-coded English
caption, so a certificate or referral carried a string that means nothing
outside DentalPin and no DNI/NIE. Pure HTML builder, no DB and no WeasyPrint.
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace as N
from uuid import uuid4

import pytest

from app.core.pdf_locales import PDF_LOCALES
from app.modules.documents.pdf import _LABELS, DocumentPDFService

PATIENT_ID = uuid4()


def _clinic() -> N:
    return N(
        id=uuid4(),
        name="Test Clinic",
        tax_id="B1",
        address={},
        settings={},
        timezone="Europe/Madrid",
        phone="",
        email="",
    )


def _patient(**kw) -> N:
    base = {
        "id": PATIENT_ID,
        "first_name": "Marta",
        "last_name": "Gil",
        "date_of_birth": date(1980, 4, 2),
        "national_id": None,
        "national_id_type": None,
    }
    base.update(kw)
    return N(**base)


def _html(patient: N, locale: str = "es") -> str:
    document = N(
        document_type="medical_certificate",
        title="Justificante",
        content={"diagnosis": "Exodoncia 38"},
    )
    return DocumentPDFService._generate_html(document, _clinic(), patient, locale, "Dr")


@pytest.mark.parametrize("locale", PDF_LOCALES)
def test_id_document_printed_under_localized_label(locale: str) -> None:
    html = _html(_patient(national_id="12345678Z", national_id_type="dni"), locale)
    assert "DNI 12345678Z" in html
    assert str(PATIENT_ID) not in html
    assert f'<div class="info-label">{_LABELS[locale]["doc"]}</div>' in html
    assert '<div class="info-label">ID</div>' not in html


def test_number_without_type_prints_the_number() -> None:
    html = _html(_patient(national_id="X1234567L"))
    assert '<div class="info-value">X1234567L</div>' in html


def test_row_omitted_without_id_document() -> None:
    html = _html(_patient())
    assert str(PATIENT_ID) not in html
    assert '<div class="info-label">Documento</div>' not in html
    assert '<div class="info-label">ID</div>' not in html


def test_id_document_is_escaped() -> None:
    html = _html(_patient(national_id="<b>1</b>", national_id_type="passport"))
    assert "PASSPORT &lt;b&gt;1&lt;/b&gt;" in html
    assert "<b>1</b>" not in html
