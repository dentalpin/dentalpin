"""Comprehensive tests for informed consent Phase 1:

A. Explicit practitioner (``professional_id``) validation and variable resolution.
B. Pure ``consent_readiness`` check, missing-data warning, draft completion
   (``overrides``, escaping, max length, ``save_to_patient`` permission gating,
   link invalidation, signed immutability, multi-tenancy).
C. Dedicated consent PDF design (all locales including RTL/CJK, logo/no-logo,
   draft/revocation/guardian/legacy-no-professional, long multi-page layout
   keeping signature block unbroken, signed text == public text, signed PDF
   bytes & SHA-256 unchanged, and byte-identical output for prescriptions,
   certificates, referrals and radiology requests).
"""

from __future__ import annotations

import base64
import hashlib
import io
import shutil
import subprocess
from datetime import UTC, date, datetime
from types import SimpleNamespace as N
from unittest.mock import patch
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import select
from weasyprint import HTML

from app.config import settings
from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.rbac import invalidate_rbac_cache
from app.core.auth.service import create_access_token, hash_password
from app.modules.documents import pdf as documents_pdf_module
from app.modules.documents.consent_markdown import render_consent_body
from app.modules.documents.consent_pdf import CONSENT_PDF_LABELS
from app.modules.documents.consent_variables import (
    build_values,
    consent_readiness,
    template_variables_used,
)
from app.modules.documents.models import ConsentEvidence, GeneratedDocument
from app.modules.documents.pdf import DocumentPDFService
from app.modules.documents.service import _documents_root


@pytest.fixture(autouse=True)
def synthetic_public_origin(monkeypatch):
    monkeypatch.setattr(settings, "ALLOWED_ORIGINS", "https://clinic.example")


def _png_data_url(color: str = "black") -> str:
    image = Image.new("RGBA", (60, 24), (0, 0, 0, 0))
    ImageDraw.Draw(image).line((4, 18, 52, 6), fill=color, width=2)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


async def _make_user(
    db_session,
    clinic_id,
    *,
    role: str,
    is_professional: bool,
    first_name: str,
    last_name: str,
    professional_id: str | None = None,
    is_active: bool = True,
) -> tuple[User, dict[str, str]]:
    user = User(
        id=uuid4(),
        email=f"{uuid4().hex[:8]}@synthetic.test",
        password_hash=hash_password("TestPass1234"),
        first_name=first_name,
        last_name=last_name,
        professional_id=professional_id,
        is_active=is_active,
    )
    db_session.add(user)
    await db_session.flush()
    db_session.add(
        ClinicMembership(
            id=uuid4(),
            user_id=user.id,
            clinic_id=clinic_id,
            role=role,
            is_professional=is_professional,
        )
    )
    await db_session.commit()
    token = create_access_token(user.id, token_version=user.token_version)
    return user, {"Authorization": f"Bearer {token}"}


def _boxes(box):
    yield box
    for child in getattr(box, "children", None) or []:
        yield from _boxes(child)


# ---------------------------------------------------------------------------
# A. Explicit practitioner & variables
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_professional_id_required_and_validated(
    client, auth_headers, test_clinic, test_patient, db_session
):
    tpl = await client.post(
        "/api/v1/documents/consent-templates",
        headers=auth_headers,
        json={"title": "Test Consent", "body": "Dr. {{ professional_name }}"},
    )
    assert tpl.status_code == 201
    template_id = tpl.json()["data"]["id"]

    # 1. Missing professional_id -> 422
    r_missing = await client.post(
        "/api/v1/documents/consents",
        headers=auth_headers,
        json={"patient_id": str(test_patient.id), "template_id": template_id},
    )
    assert r_missing.status_code == 422

    # 2. Non-professional issuer (default admin with is_professional=False) -> 422
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    admin_id = me.json()["data"]["user"]["id"]
    r_non_pro_self = await client.post(
        "/api/v1/documents/consents",
        headers=auth_headers,
        json={
            "patient_id": str(test_patient.id),
            "template_id": template_id,
            "professional_id": admin_id,
        },
    )
    assert r_non_pro_self.status_code == 422

    # 3. Receptionist (non-professional) -> 422
    recep, _ = await _make_user(
        db_session,
        test_clinic.id,
        role="receptionist",
        is_professional=False,
        first_name="Cristina",
        last_name="Recepcion",
    )
    r_recep = await client.post(
        "/api/v1/documents/consents",
        headers=auth_headers,
        json={
            "patient_id": str(test_patient.id),
            "template_id": template_id,
            "professional_id": str(recep.id),
        },
    )
    assert r_recep.status_code == 422

    # 4. Inactive practitioner -> 422
    inactive_doc, _ = await _make_user(
        db_session,
        test_clinic.id,
        role="dentist",
        is_professional=True,
        first_name="Inactivo",
        last_name="Doctor",
        is_active=False,
    )
    r_inactive = await client.post(
        "/api/v1/documents/consents",
        headers=auth_headers,
        json={
            "patient_id": str(test_patient.id),
            "template_id": template_id,
            "professional_id": str(inactive_doc.id),
        },
    )
    assert r_inactive.status_code == 422

    # 5. Practitioner from another clinic -> 422
    other_clinic = Clinic(id=uuid4(), name="Other Clinic", tax_id="B99999999")
    db_session.add(other_clinic)
    await db_session.flush()
    foreign_doc, _ = await _make_user(
        db_session,
        other_clinic.id,
        role="dentist",
        is_professional=True,
        first_name="Foreign",
        last_name="Doctor",
    )
    r_foreign = await client.post(
        "/api/v1/documents/consents",
        headers=auth_headers,
        json={
            "patient_id": str(test_patient.id),
            "template_id": template_id,
            "professional_id": str(foreign_doc.id),
        },
    )
    assert r_foreign.status_code == 422

    # 6. Unknown UUID -> 422
    r_unknown = await client.post(
        "/api/v1/documents/consents",
        headers=auth_headers,
        json={
            "patient_id": str(test_patient.id),
            "template_id": template_id,
            "professional_id": str(uuid4()),
        },
    )
    assert r_unknown.status_code == 422


@pytest.mark.asyncio
async def test_reception_creates_consent_using_chosen_doctor_variables(
    client, auth_headers, test_clinic, test_patient, db_session
):
    """Non-practitioner prepares consent; variables come from chosen practitioner, not issuer."""
    doctor, _ = await _make_user(
        db_session,
        test_clinic.id,
        role="dentist",
        is_professional=True,
        first_name="Marian",
        last_name="Ejemplo",
        professional_id="28/12345",
    )
    tpl = await client.post(
        "/api/v1/documents/consent-templates",
        headers=auth_headers,
        json={
            "title": "Blanqueamiento",
            "body": "Dr. {{ professional_name }} · Col. {{ professional_license }}",
        },
    )
    assert tpl.status_code == 201
    created = await client.post(
        "/api/v1/documents/consents",
        headers=auth_headers,
        json={
            "patient_id": str(test_patient.id),
            "template_id": tpl.json()["data"]["id"],
            "professional_id": str(doctor.id),
        },
    )
    assert created.status_code == 201, created.text
    doc_id = created.json()["data"]["id"]
    doc = await db_session.get(GeneratedDocument, doc_id)
    assert doc.professional_id == doctor.id
    assert doc.created_by != doctor.id
    assert doc.content["text"] == "Dr. Marian Ejemplo · Col. 28/12345"
    assert created.json()["data"]["missing_variables"] == []


# ---------------------------------------------------------------------------
# B. Pure readiness check, overrides, save_to_patient & link invalidation
# ---------------------------------------------------------------------------


def test_consent_readiness_only_reports_missing_variables_used_by_template():
    patient = N(
        first_name="Paula",
        last_name="Ejemplo",
        national_id=None,
        date_of_birth=None,
        phone=None,
    )
    doctor = N(first_name="Marian", last_name="Ejemplo", professional_id=None)
    values = build_values(
        patient=patient,
        clinic_name="Clinica Ejemplo",
        user=doctor,
        today=date(2026, 12, 23),
        locale="es",
    )
    body = "Paciente {{ patient_name }} con DNI {{ patient_id_document }} y Dr. {{ professional_name }}"
    assert template_variables_used(body) == [
        "patient_name",
        "patient_id_document",
        "professional_name",
    ]
    # Birth date, phone and license are missing in values, but NOT used by the template.
    assert consent_readiness(body, values) == ["patient_id_document"]

    # When supplied via overrides, missing becomes empty.
    values_with_override = build_values(
        patient=patient,
        clinic_name="Clinica Ejemplo",
        user=doctor,
        today=date(2026, 12, 23),
        locale="es",
        overrides={"patient_id_document": "12345678Z"},
    )
    assert consent_readiness(body, values_with_override) == []


@pytest.mark.asyncio
async def test_complete_draft_overrides_escaping_validation_and_link_invalidation(
    client, auth_headers, test_clinic, test_patient, db_session
):
    doctor, _ = await _make_user(
        db_session,
        test_clinic.id,
        role="dentist",
        is_professional=True,
        first_name="Marian",
        last_name="Ejemplo",
        professional_id=None,
    )
    test_patient.national_id = None
    test_patient.date_of_birth = None
    test_patient.phone = None
    await db_session.commit()

    body = (
        "Yo {{ patient_name }}, DNI {{ patient_id_document }}, "
        "nacido {{ patient_birth_date }}, tel {{ patient_phone }}.\n"
        "Dr. {{ professional_name }}, col {{ professional_license }}."
    )
    tpl = await client.post(
        "/api/v1/documents/consent-templates",
        headers=auth_headers,
        json={"title": "Blanqueamiento", "body": body},
    )
    created = await client.post(
        "/api/v1/documents/consents",
        headers=auth_headers,
        json={
            "patient_id": str(test_patient.id),
            "template_id": tpl.json()["data"]["id"],
            "professional_id": str(doctor.id),
        },
    )
    assert created.status_code == 201
    data = created.json()["data"]
    assert data["missing_variables"] == [
        "patient_id_document",
        "patient_birth_date",
        "patient_phone",
        "professional_license",
    ]
    doc_id = data["id"]

    # Issue a signing link BEFORE completing the draft.
    old_link = await client.post(
        f"/api/v1/documents/consents/{doc_id}/links?purpose=sign", headers=auth_headers
    )
    assert old_link.status_code == 201
    old_token = old_link.json()["data"]["token"]

    # Validation: oversized DNI (>50) and unknown override field -> 422.
    bad_len = await client.post(
        f"/api/v1/documents/consents/{doc_id}/complete",
        headers=auth_headers,
        json={"overrides": {"patient_id_document": "X" * 51}},
    )
    assert bad_len.status_code == 422

    bad_extra = await client.post(
        f"/api/v1/documents/consents/{doc_id}/complete",
        headers=auth_headers,
        json={"overrides": {"patient_name": "Injected"}},
    )
    assert bad_extra.status_code == 422

    # Complete with hostile Markdown characters in overrides + save_to_patient=True.
    completed = await client.post(
        f"/api/v1/documents/consents/{doc_id}/complete",
        headers=auth_headers,
        json={
            "overrides": {
                "patient_id_document": "*12345678Z*",
                "patient_birth_date": "1990-05-14",
                "patient_phone": "+34600111222",
                "professional_license": "# 28/99999",
            },
            "save_to_patient": True,
        },
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["data"]["missing_variables"] == []

    # Hostile Markdown must render literally without injecting emphasis or headings.
    html = render_consent_body(completed.json()["data"]["text"])
    assert "<em>" not in html and "<h2>" not in html and "<h3>" not in html
    assert "*12345678Z*" in html
    assert "# 28/99999" in html

    # Old link MUST be invalidated so nobody can sign the stale draft text!
    stale_check = await client.get(
        "/api/v1/documents/public/consents/current",
        headers={"Authorization": f"Bearer {old_token}"},
    )
    assert stale_check.status_code == 404

    # Patient fields were saved; doctor's User.professional_id was NOT mutated.
    await db_session.refresh(test_patient)
    await db_session.refresh(doctor)
    assert test_patient.national_id == "*12345678Z*"
    assert test_patient.date_of_birth == date(1990, 5, 14)
    assert test_patient.phone == "+34600111222"
    assert doctor.professional_id is None


@pytest.mark.asyncio
async def test_save_to_patient_requires_patients_write_and_enforces_clinic_isolation(
    client, auth_headers, test_clinic, test_patient, db_session, monkeypatch
):
    from app.core.auth.models import Permission, Role, RolePermission

    monkeypatch.setattr(settings, "RBAC_FROM_DB", True)
    invalidate_rbac_cache()
    # Custom role with documents.read + documents.write + patients.read, but NO patients.write.
    role_row = Role(id=uuid4(), clinic_id=test_clinic.id, name="consent_only", is_system=False)
    db_session.add(role_row)
    await db_session.flush()
    for code, module in (
        ("documents.read", "documents"),
        ("documents.write", "documents"),
        ("patients.read", "patients"),
    ):
        perm_row = (
            await db_session.execute(select(Permission).where(Permission.code == code))
        ).scalar_one_or_none()
        if perm_row is None:
            perm_row = Permission(id=uuid4(), module=module, code=code)
            db_session.add(perm_row)
            await db_session.flush()
        db_session.add(RolePermission(id=uuid4(), role_id=role_row.id, permission_id=perm_row.id))

    doctor, doctor_headers = await _make_user(
        db_session,
        test_clinic.id,
        role="consent_only",
        is_professional=True,
        first_name="Lucia",
        last_name="Doctor",
    )
    test_patient.national_id = None
    await db_session.commit()
    invalidate_rbac_cache()

    try:
        tpl = await client.post(
            "/api/v1/documents/consent-templates",
            headers=doctor_headers,
            json={"title": "Consent", "body": "DNI {{ patient_id_document }}"},
        )
        assert tpl.status_code == 201, tpl.text
        created = await client.post(
            "/api/v1/documents/consents",
            headers=doctor_headers,
            json={
                "patient_id": str(test_patient.id),
                "template_id": tpl.json()["data"]["id"],
                "professional_id": str(doctor.id),
            },
        )
        assert created.status_code == 201, created.text
        doc_id = created.json()["data"]["id"]

        # Attempting save_to_patient without patients.write -> 403, patient untouched.
        denied = await client.post(
            f"/api/v1/documents/consents/{doc_id}/complete",
            headers=doctor_headers,
            json={"overrides": {"patient_id_document": "99887766A"}, "save_to_patient": True},
        )
        assert denied.status_code == 403
        await db_session.refresh(test_patient)
        assert test_patient.national_id is None

        # Completing with save_to_patient=False succeeds and updates only the draft.
        ok = await client.post(
            f"/api/v1/documents/consents/{doc_id}/complete",
            headers=doctor_headers,
            json={"overrides": {"patient_id_document": "99887766A"}, "save_to_patient": False},
        )
        assert ok.status_code == 200
        assert "99887766A" in ok.json()["data"]["text"]
        await db_session.refresh(test_patient)
        assert test_patient.national_id is None
    finally:
        monkeypatch.setattr(settings, "RBAC_FROM_DB", False)
        invalidate_rbac_cache()

    # Another clinic cannot complete this draft -> 404.
    other_clinic = Clinic(id=uuid4(), name="Foreign Clinic", tax_id="B77777777")
    db_session.add(other_clinic)
    await db_session.flush()
    _, foreign_headers = await _make_user(
        db_session,
        other_clinic.id,
        role="admin",
        is_professional=False,
        first_name="Other",
        last_name="Admin",
    )
    cross = await client.post(
        f"/api/v1/documents/consents/{doc_id}/complete",
        headers=foreign_headers,
        json={"overrides": {"patient_id_document": "11111111B"}},
    )
    assert cross.status_code == 404


@pytest.mark.asyncio
async def test_signed_consent_cannot_be_completed_and_legacy_bytes_stay_intact(
    client, auth_headers, test_clinic, test_patient, db_session
):
    doctor, _ = await _make_user(
        db_session,
        test_clinic.id,
        role="dentist",
        is_professional=True,
        first_name="Marian",
        last_name="Ejemplo",
        professional_id="28/00001",
    )
    tpl = await client.post(
        "/api/v1/documents/consent-templates",
        headers=auth_headers,
        json={"title": "Signed Consent", "body": "Text {{ patient_id_document }}"},
    )
    created = await client.post(
        "/api/v1/documents/consents",
        headers=auth_headers,
        json={
            "patient_id": str(test_patient.id),
            "template_id": tpl.json()["data"]["id"],
            "professional_id": str(doctor.id),
        },
    )
    doc_id = created.json()["data"]["id"]

    # Simulate an already-signed consent persisted with old-design bytes & SHA-256.
    legacy_bytes = b"%PDF-1.4\n%LEGACY-SIGNED-CONSENT-BYTES-VERBATIM\n%%EOF\n"
    legacy_sha = hashlib.sha256(legacy_bytes).hexdigest()
    evidence_id = uuid4()
    target = _documents_root() / str(test_clinic.id) / f"consent-{evidence_id}.pdf"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(legacy_bytes)
    db_session.add(
        ConsentEvidence(
            id=evidence_id,
            clinic_id=test_clinic.id,
            document_id=doc_id,
            purpose="sign",
            signer_name="Legacy Patient",
            relationship_to_patient="patient",
            signed_at=datetime.now(UTC),
            sha256=legacy_sha,
            file_path=f"documents/{test_clinic.id}/consent-{evidence_id}.pdf",
        )
    )
    doc = await db_session.get(GeneratedDocument, doc_id)
    doc.status = "generated"
    doc.file_path = f"documents/{test_clinic.id}/consent-{evidence_id}.pdf"
    await db_session.commit()

    # Completing a signed consent -> 409.
    refused = await client.post(
        f"/api/v1/documents/consents/{doc_id}/complete",
        headers=auth_headers,
        json={"overrides": {"patient_id_document": "12345678Z"}},
    )
    assert refused.status_code == 409

    # Evidence download returns exact legacy bytes & sha256 verbatim (never regenerated).
    dl_evidence = await client.get(
        f"/api/v1/documents/consents/{doc_id}/evidence/sign/download", headers=auth_headers
    )
    assert dl_evidence.status_code == 200
    assert dl_evidence.content == legacy_bytes
    assert hashlib.sha256(dl_evidence.content).hexdigest() == legacy_sha

    # Generic document download also serves the exact signed evidence bytes verbatim.
    dl_doc = await client.get(f"/api/v1/documents/{doc_id}/download", headers=auth_headers)
    assert dl_doc.status_code == 200
    assert dl_doc.content == legacy_bytes


@pytest.mark.asyncio
async def test_signed_pdf_body_matches_public_consent_text(
    client, auth_headers, test_clinic, test_patient, db_session
):
    if not shutil.which("pdftotext"):
        pytest.skip("pdftotext is required to verify rendered PDF text")
    doctor, _ = await _make_user(
        db_session,
        test_clinic.id,
        role="dentist",
        is_professional=True,
        first_name="Marian",
        last_name="Ejemplo",
        professional_id="28/12345",
    )
    test_patient.national_id = "12345678Z"
    test_patient.date_of_birth = date(1990, 1, 1)
    await db_session.commit()

    body = (
        "## Información clínica\n\n"
        "Declaro que Dr. {{ professional_name }} (col. {{ professional_license }}) "
        "me ha explicado el procedimiento para {{ patient_name }} ({{ patient_id_document }}).\n\n"
        "- Sensibilidad temporal\n"
        "- Revisión posterior"
    )
    tpl = await client.post(
        "/api/v1/documents/consent-templates",
        headers=auth_headers,
        json={"title": "Blanqueamiento dental", "body": body},
    )
    created = await client.post(
        "/api/v1/documents/consents",
        headers=auth_headers,
        json={
            "patient_id": str(test_patient.id),
            "template_id": tpl.json()["data"]["id"],
            "professional_id": str(doctor.id),
        },
    )
    doc_id = created.json()["data"]["id"]
    link = await client.post(
        f"/api/v1/documents/consents/{doc_id}/links?purpose=sign", headers=auth_headers
    )
    token = link.json()["data"]["token"]

    pub = await client.get(
        "/api/v1/documents/public/consents/current",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert pub.status_code == 200
    pub_data = pub.json()["data"]
    assert pub_data["professional"] == "Marian Ejemplo"

    signed = await client.post(
        "/api/v1/documents/public/consents/current/sign",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "signer_name": "Test Patient",
            "relationship_to_patient": "patient",
            "signature": _png_data_url(),
        },
    )
    assert signed.status_code == 200

    pdf = await client.get(
        f"/api/v1/documents/consents/{doc_id}/evidence/sign/download", headers=auth_headers
    )
    assert pdf.status_code == 200
    extracted = " ".join(
        subprocess.run(["pdftotext", "-", "-"], input=pdf.content, capture_output=True, check=True)
        .stdout.decode()
        .split()
    )
    assert "Blanqueamiento dental" in extracted
    assert "Información clínica" in extracted
    assert "Declaro que Dr. Marian Ejemplo (col. 28/12345)" in extracted
    assert "Sensibilidad temporal" in extracted
    assert "Revisión posterior" in extracted
    assert "Generado con DentalPin" not in extracted


# ---------------------------------------------------------------------------
# C. Dedicated Consent PDF rendering & non-consent snapshot parity
# ---------------------------------------------------------------------------


def _sample_clinic(*, with_logo: bool = True) -> N:
    letterhead = {}
    if with_logo:
        letterhead["logo"] = _png_data_url("#126d77")
    return N(
        name="Clínica Dental Ejemplo",
        address={"street": "Calle Ejemplo 1", "postal_code": "28231", "city": "Madrid"},
        phone="910 000 000",
        email="info@ejemplo.test",
        tax_id="B00000000",
        settings={"documents": {"letterhead": letterhead}},
        timezone="Europe/Madrid",
    )


def _sample_patient() -> N:
    return N(
        id=uuid4(),
        first_name="Paula",
        last_name="Ejemplo García",
        national_id="12345678Z",
        national_id_type="dni",
        date_of_birth=date(1990, 1, 1),
    )


def _sample_doctor() -> N:
    return N(first_name="Marian", last_name="Ejemplo", professional_id="28/00000")


@pytest.mark.parametrize("locale", ["es", "en", "ar", "zh-CN", "fa"])
@pytest.mark.parametrize("with_logo", [True, False])
def test_consent_pdf_locales_rtl_cjk_logo_and_no_logo(locale: str, with_logo: bool):
    doc = N(
        document_type="informed_consent",
        title="Blanqueamiento dental",
        content={
            "text": "## Información\n\nTexto de ejemplo del consentimiento.\n\n- Punto uno\n- Punto dos",
            "signature": _png_data_url(),
            "signer_name": "Paula Ejemplo García",
            "relationship_to_patient": "patient",
            "signed_at": "23/12/2026 12:37 CET",
            "purpose": "sign",
        },
    )
    html = DocumentPDFService._generate_html(
        doc,
        _sample_clinic(with_logo=with_logo),
        _sample_patient(),
        locale,
        "",
        professional=_sample_doctor(),
    )
    if locale in ("ar", "fa"):
        assert 'dir="rtl"' in html
    else:
        assert 'dir="rtl"' not in html
    if with_logo:
        assert '<img class="clinic-logo"' in html
        assert '<div class="clinic-name">' not in html
    else:
        assert '<img class="clinic-logo"' not in html
        assert '<div class="clinic-name">Clínica Dental Ejemplo</div>' in html
    assert "Generado con DentalPin" not in html
    assert "Generated with DentalPin" not in html
    assert CONSENT_PDF_LABELS[locale]["practitioner"] in html
    assert "Marian Ejemplo" in html
    assert "28/00000" in html

    pdf = DocumentPDFService._html_to_pdf(html)
    assert pdf.startswith(b"%PDF-")


def test_consent_pdf_draft_revocation_guardian_and_legacy_without_professional():
    clinic = _sample_clinic(with_logo=False)
    patient = _sample_patient()

    # Draft without signature -> visible BORRADOR badge, no legacy professional invented.
    legacy_draft = N(
        document_type="informed_consent",
        title="Implante dental",
        content={"text": "Cláusula de borrador."},
    )
    draft_html = DocumentPDFService._generate_html(
        legacy_draft, clinic, patient, "es", "Recepción", professional=None
    )
    assert "BORRADOR" in draft_html
    assert "Facultativo" not in draft_html
    assert "Recepción" not in draft_html

    # Revocation with guardian + signer_id_document.
    revocation = N(
        document_type="informed_consent",
        title="Implante dental",
        content={
            "text": "Cláusula original.",
            "purpose": "revoke",
            "signature": _png_data_url(),
            "signer_name": "Carlos Tutor",
            "relationship_to_patient": "guardian",
            "signer_id_document": "87654321X",
            "signed_at": "23/12/2026 13:00 CET",
        },
    )
    rev_html = DocumentPDFService._generate_html(
        revocation, clinic, patient, "es", "", professional=_sample_doctor()
    )
    assert "Revocación de consentimiento" in rev_html
    assert "El firmante revoca el consentimiento anterior." in rev_html
    assert "Carlos Tutor" in rev_html
    assert "Tutor legal" in rev_html
    assert "87654321X" in rev_html
    assert "BORRADOR" not in rev_html


def test_long_consent_spans_more_than_three_pages_without_splitting_signatures():
    long_body = "\n\n".join(
        f"## Sección {i}\n\n"
        + " ".join(
            f"Cláusula {i}.{j}: explicación detallada del procedimiento odontológico, "
            "riesgos previsibles, alternativas terapéuticas y cuidados posteriores."
            for j in range(1, 5)
        )
        for i in range(1, 22)
    )
    doc = N(
        document_type="informed_consent",
        title="Consentimiento extenso de prueba",
        content={
            "text": long_body,
            "signature": _png_data_url(),
            "signer_name": "Paula Ejemplo García",
            "relationship_to_patient": "patient",
            "signed_at": "23/12/2026 12:37 CET",
            "purpose": "sign",
        },
    )
    html = DocumentPDFService._generate_html(
        doc,
        _sample_clinic(with_logo=True),
        _sample_patient(),
        "es",
        "",
        professional=_sample_doctor(),
    )
    pages = HTML(string=html).render().pages
    assert len(pages) > 3, f"expected >3 pages, got {len(pages)}"

    # The .signatures block must appear intact on a single page (never split across pages).
    sig_pages = []
    for idx, page in enumerate(pages):
        has_sig = any(
            getattr(box, "element", None) is not None
            and "signatures" in (box.element.get("class") or "").split()
            for box in _boxes(page._page_box)
        )
        if has_sig:
            sig_pages.append(idx)
    assert len(sig_pages) == 1, f"signature block split across pages: {sig_pages}"
    assert sig_pages[0] == len(pages) - 1


@pytest.mark.parametrize("sections", range(3, 24))
def test_signatures_never_sit_alone_on_the_last_page(sections: int):
    """Whatever the text length, the last page keeps some of the text it certifies."""
    body = "\n\n".join(
        f"## Sección {i}\n\n"
        + " ".join(
            f"Cláusula {i}.{j}: explicación detallada del procedimiento odontológico, "
            "riesgos previsibles, alternativas terapéuticas y cuidados posteriores."
            for j in range(1, 4)
        )
        for i in range(1, sections)
    )
    doc = N(
        document_type="informed_consent",
        title="Consentimiento de prueba",
        content={
            "text": body + "\n\nEn Clínica Dental Ejemplo, a 23/12/2026.",
            "signature": _png_data_url(),
            "signer_name": "Paula Ejemplo García",
            "relationship_to_patient": "patient",
            "signed_at": "23/12/2026 12:37 CET",
            "purpose": "sign",
        },
    )
    html = DocumentPDFService._generate_html(
        doc,
        _sample_clinic(with_logo=False),
        _sample_patient(),
        "es",
        "",
        professional=_sample_doctor(),
    )
    pages = HTML(string=html).render().pages
    last = pages[-1]
    tags = [getattr(getattr(box, "element", None), "tag", None) for box in _boxes(last._page_box)]
    assert "p" in tags, f"signatures alone on the last page ({len(pages)} pages)"


def test_footer_phone_number_never_wraps():
    clinic = _sample_clinic(with_logo=False)
    clinic.phone = "910 000 123"
    doc = N(document_type="informed_consent", title="T", content={"text": "Texto."})
    html = DocumentPDFService._generate_html(
        doc, clinic, _sample_patient(), "es", "", professional=_sample_doctor()
    )
    assert "910\u00a0000\u00a0123" in html
    assert "910 000 123" not in html


_PRE_CHANGE_HTML_SNAPSHOTS = {
    "prescription": "0c4b7309d78bef62c75a95e8d6a54b073c90a6536b22cfcb1b65765a128acde8",
    "medical_certificate": "540aaf643138a1db5f7cc899e2b03dd4ad223b90901e98059d9d018900e3c509",
    "referral": "5aaa19e99ee209c200a7ab3607aea45c77b0acf73030fa0f39dc37727b1c0424",
    "radiology_request": "194a62e5bb77c273bbe0f55d3a5e8d7a190ec56b5e00cf3e0a127e10d3fd1a7a",
}


class _FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 23, 12, 0, tzinfo=tz or UTC)


@pytest.mark.parametrize(
    ("doc_type", "content"),
    [
        (
            "prescription",
            {
                "diagnosis": "Infección dental",
                "medications": [
                    {
                        "name": "Amoxicilina 500 mg",
                        "dose": "1 comprimido",
                        "frequency": "cada 8 h",
                        "duration": "7 días",
                        "notes": "Tomar con comida",
                    }
                ],
                "notes": "Revisar en 7 días",
            },
        ),
        (
            "medical_certificate",
            {
                "diagnosis": "Exodoncia 38",
                "description": "Reposo relativo 48h",
                "recommendations": "Frío local",
                "valid_from": "2026-12-23",
                "valid_until": "2026-12-25",
            },
        ),
        (
            "referral",
            {
                "referred_to": "Dr. Especialista",
                "specialty": "Cirugía maxilofacial",
                "reason": "Valoración cordal incluido",
                "clinical_summary": "Dolor intermitente",
                "notes": "Adjunta ortopantomografía",
            },
        ),
        (
            "radiology_request",
            {
                "exam_type": "CBCT",
                "region": "Cuadrante 3",
                "clinical_question": "Relación con nervio dentario",
                "notes": "Urgente",
            },
        ),
    ],
)
def test_non_consent_documents_keep_generic_layout_unchanged(doc_type: str, content: dict):
    """Prescriptions, certificates, referrals and radiology requests are byte-identical."""
    doc = N(document_type=doc_type, title="Documento clínico", content=content)
    clinic = N(
        name="Clínica Dental Ejemplo",
        address={"street": "Calle Ejemplo 1", "postal_code": "28231", "city": "Madrid"},
        phone="910 000 000",
        email="info@ejemplo.test",
        tax_id="B00000000",
        settings={},
        timezone="Europe/Madrid",
    )
    patient = N(
        id="00000000-0000-0000-0000-000000000001",
        first_name="Paula",
        last_name="Ejemplo García",
        national_id="12345678Z",
        national_id_type="dni",
        date_of_birth=date(1990, 1, 1),
    )

    with patch.object(documents_pdf_module, "datetime", _FixedDatetime):
        html_without_pro = DocumentPDFService._generate_html(
            doc, clinic, patient, "es", "Dr. Emisor"
        )
        html_with_pro = DocumentPDFService._generate_html(
            doc, clinic, patient, "es", "Dr. Emisor", professional=_sample_doctor()
        )
    assert html_without_pro == html_with_pro
    assert (
        hashlib.sha256(html_without_pro.encode("utf-8")).hexdigest()
        == _PRE_CHANGE_HTML_SNAPSHOTS[doc_type]
    )


async def test_public_payload_carries_strip_data_only_while_the_link_is_valid(
    client, auth_headers, test_clinic, test_patient, db_session
):
    """The signing page shows what the PDF shows; an expired or used link reveals nothing."""
    doctor, _ = await _make_user(
        db_session,
        test_clinic.id,
        role="dentist",
        is_professional=True,
        first_name="Marian",
        last_name="Ejemplo",
        professional_id="28/12345",
    )
    test_patient.national_id = "12345678Z"
    test_patient.national_id_type = "dni"
    test_patient.date_of_birth = date(1990, 1, 2)
    clinic = await db_session.get(Clinic, test_clinic.id)
    clinic.settings = {"documents": {"letterhead": {"logo": _png_data_url()}}}
    await db_session.commit()

    tpl = await client.post(
        "/api/v1/documents/consent-templates",
        headers=auth_headers,
        json={"title": "Sintético", "body": "Texto de prueba."},
    )
    created = await client.post(
        "/api/v1/documents/consents",
        headers=auth_headers,
        json={
            "patient_id": str(test_patient.id),
            "template_id": tpl.json()["data"]["id"],
            "professional_id": str(doctor.id),
        },
    )
    doc_id = created.json()["data"]["id"]
    link = await client.post(
        f"/api/v1/documents/consents/{doc_id}/links?purpose=sign", headers=auth_headers
    )
    token = link.json()["data"]["token"]
    headers = {"Authorization": f"Bearer {token}"}
    pub = await client.get("/api/v1/documents/public/consents/current", headers=headers)
    data = pub.json()["data"]
    assert data["professional_license"] == "28/12345"
    assert data["clinic_logo"].startswith("data:image/png;base64,")
    assert data["patient_id_document"] == "DNI 12345678Z"
    assert data["patient_national_id"] == "12345678Z"
    assert "1990" in data["patient_birth_date"]

    # Once used, the same link is a 404 with no data at all.
    signed = await client.post(
        "/api/v1/documents/public/consents/current/sign",
        headers=headers,
        json={
            "signer_name": "Synthetic signer",
            "relationship_to_patient": "patient",
            "signature": _png_data_url(),
        },
    )
    assert signed.status_code == 200, signed.text
    again = await client.get("/api/v1/documents/public/consents/current", headers=headers)
    assert again.status_code == 404
    assert "12345678Z" not in again.text and "1990" not in again.text


def test_treatment_teeth_is_a_completable_variable_that_does_not_block():
    body = "Pieza(s) a tratar: {{ treatment_teeth }}"
    values = {"treatment_teeth": None}
    assert consent_readiness(body, values) == ["treatment_teeth"]
    assert consent_readiness(body, {"treatment_teeth": "36"}) == []
    # A template that does not use it never reports it.
    assert consent_readiness("Texto", values) == []


async def test_treatment_teeth_override_fills_the_draft_without_touching_the_patient(
    client, auth_headers, test_clinic, test_patient, db_session
):
    doctor, _ = await _make_user(
        db_session,
        test_clinic.id,
        role="dentist",
        is_professional=True,
        first_name="Marian",
        last_name="Ejemplo",
        professional_id="28/12345",
    )
    tpl = await client.post(
        "/api/v1/documents/consent-templates",
        headers=auth_headers,
        json={"title": "Endodoncia", "body": "Pieza(s) a tratar: {{ treatment_teeth }}"},
    )
    base = {
        "patient_id": str(test_patient.id),
        "template_id": tpl.json()["data"]["id"],
        "professional_id": str(doctor.id),
    }
    created = await client.post("/api/v1/documents/consents", headers=auth_headers, json=base)
    assert created.json()["data"]["missing_variables"] == ["treatment_teeth"]
    doc_id = created.json()["data"]["id"]
    done = await client.post(
        f"/api/v1/documents/consents/{doc_id}/complete",
        headers=auth_headers,
        json={"overrides": {"treatment_teeth": "36, 37"}, "save_to_patient": True},
    )
    assert done.status_code == 200
    assert done.json()["data"]["missing_variables"] == []
    assert "Pieza(s) a tratar: 36, 37" in done.json()["data"]["text"]


def test_consent_pdf_practitioner_has_name_and_licence_but_no_empty_signature_line():
    clinic = _sample_clinic(with_logo=False)
    doc = N(
        document_type="informed_consent",
        title="Endodoncia",
        content={
            "text": "Texto.",
            "signature": _png_data_url(),
            "signer_name": "Paciente Sintético",
            "relationship_to_patient": "patient",
            "signed_at": "23/12/2026 13:00 CET",
        },
    )
    professional = N(
        first_name="Marian",
        last_name="Ejemplo",
        professional_id="28/12345",
        email="m@example.test",
    )
    html = DocumentPDFService._generate_html(
        doc, clinic, _sample_patient(), "es", "", professional=professional
    )
    assert 'class="sig-col sig-col-prof"' in html
    assert "Marian Ejemplo" in html and "28/12345" in html
    # The patient keeps their signature area and line; only one blank area exists (drafts).
    assert html.count('class="sig-area sig-area-blank"') == 0
    assert html.count('class="sig-line"') == 1
