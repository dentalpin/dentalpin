"""Tests for GO: patient treatment reports, completed treatment summaries, and attendance certificates."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.service import create_access_token, hash_password
from app.modules.activity_journal.models import ActivityJournalEntry
from app.modules.documents.models import GeneratedDocument
from app.modules.documents.pdf import DocumentPDFService
from app.modules.patients.models import Patient


async def _make_user_headers(
    db: AsyncSession,
    clinic: Clinic,
    *,
    role: str,
    email_prefix: str = "user",
    professional_id: str | None = None,
    is_professional: bool = False,
) -> tuple[User, dict[str, str]]:
    user = User(
        id=uuid4(),
        email=f"{email_prefix}-{uuid4().hex[:8]}@ejemplo.invalid",
        password_hash=hash_password("TestPass123!"),
        first_name="Marta",
        last_name="Demo",
        professional_id=professional_id,
        is_active=True,
    )
    db.add(user)
    await db.flush()
    membership = ClinicMembership(
        id=uuid4(),
        user_id=user.id,
        clinic_id=clinic.id,
        role=role,
        is_professional=is_professional,
    )
    db.add(membership)
    await db.flush()
    token = create_access_token(user.id, token_version=user.token_version)
    return user, {"Authorization": f"Bearer {token}", "X-Clinic-ID": str(clinic.id)}


# ---------------------------------------------------------------------------
# Schema validation & review gating
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_treatment_report_lifecycle_and_review_gate(
    client, auth_headers, test_patient: Patient
) -> None:
    """Draft without reviewed saves fine, generate without reviewed is 422, reviewed generates PDF."""
    patient_id = str(test_patient.id)

    # Create unreviewed draft
    res = await client.post(
        "/api/v1/documents",
        headers=auth_headers,
        json={
            "patient_id": patient_id,
            "document_type": "treatment_report",
            "title": "Informe de necesidad de tratamiento",
            "content": {
                "addressee": "Otro dentista / especialista",
                "treatment": "Exodoncia",
                "tooth": "3.6",
                "reason": "presenta una caries extensa que no permite su restauración",
                "in_orthodontics": True,
                "extra": "Se adjunta radiografía panorámica.",
                "doctor_name": "Dra. Marta Demo",
                "doctor_license": "28/00000",
                "reviewed": False,
            },
        },
    )
    assert res.status_code == 201
    doc = res.json()["data"]
    doc_id = doc["id"]
    assert doc["status"] == "draft"
    assert doc["content"]["reviewed"] is False

    # Generating without reviewed=True must fail with 422
    gen_fail = await client.post(
        "/api/v1/documents/generate",
        headers=auth_headers,
        json={"document_id": doc_id},
    )
    assert gen_fail.status_code == 422

    # Mark reviewed=True and generate
    updated_content = {**doc["content"], "reviewed": True}
    patch_res = await client.patch(
        f"/api/v1/documents/{doc_id}",
        headers=auth_headers,
        json={"content": updated_content},
    )
    assert patch_res.status_code == 200, patch_res.text
    assert patch_res.json()["data"]["content"]["reviewed"] is True

    gen_ok = await client.post(
        "/api/v1/documents/generate?locale=es",
        headers=auth_headers,
        json={"document_id": doc_id},
    )
    assert gen_ok.status_code == 200
    assert gen_ok.json()["data"]["status"] == "generated"

    dl = await client.get(f"/api/v1/documents/{doc_id}/download", headers=auth_headers)
    assert dl.status_code == 200
    assert dl.headers["content-type"] == "application/pdf"
    assert dl.content.startswith(b"%PDF")


@pytest.mark.asyncio
async def test_treatment_summary_lifecycle_and_review_gate(
    client, auth_headers, test_patient: Patient
) -> None:
    """treatment_summary requires reviewed=True before generating PDF."""
    res = await client.post(
        "/api/v1/documents",
        headers=auth_headers,
        json={
            "patient_id": str(test_patient.id),
            "document_type": "treatment_summary",
            "title": "Informe de tratamientos realizados",
            "content": {
                "addressee": "Compañía de seguros",
                "items": [
                    {"date": "2026-10-12", "treatment": "Obturación", "tooth": "2.4"},
                    {"date": "2026-11-03", "treatment": "Limpieza dental", "tooth": ""},
                ],
                "doctor_name": "Dra. Marta Demo",
                "doctor_license": "28/00001",
                "reviewed": False,
            },
        },
    )
    assert res.status_code == 201
    doc = res.json()["data"]
    doc_id = doc["id"]

    # Unreviewed -> 422
    gen_fail = await client.post(
        "/api/v1/documents/generate",
        headers=auth_headers,
        json={"document_id": doc_id},
    )
    assert gen_fail.status_code == 422

    # Reviewed -> 200
    patch_res = await client.patch(
        f"/api/v1/documents/{doc_id}",
        headers=auth_headers,
        json={"content": {**doc["content"], "reviewed": True}},
    )
    assert patch_res.status_code == 200, patch_res.text

    gen_ok = await client.post(
        "/api/v1/documents/generate?locale=es",
        headers=auth_headers,
        json={"document_id": doc_id},
    )
    assert gen_ok.status_code == 200
    assert gen_ok.json()["data"]["status"] == "generated"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "forbidden_field",
    [
        {"diagnosis": "Caries"},
        {"treatment": "Exodoncia"},
        {"tooth": "3.6"},
        {"reason": "Dolor"},
        {"appointment_type": "Cirugía"},
        {"notes": "Sensibilidad"},
        {"extra": "Dato clínico"},
    ],
)
async def test_attendance_certificate_rejects_clinical_fields(
    client, auth_headers, test_patient: Patient, forbidden_field: dict
) -> None:
    """attendance_certificate forbids any extra/clinical keys (422)."""
    res = await client.post(
        "/api/v1/documents",
        headers=auth_headers,
        json={
            "patient_id": str(test_patient.id),
            "document_type": "attendance_certificate",
            "title": "Justificante de asistencia",
            "content": {
                "date": "2026-12-30",
                "attended_by": "patient",
                **forbidden_field,
            },
        },
    )
    assert res.status_code == 422


@pytest.mark.asyncio
async def test_attendance_certificate_validation_errors(
    client, auth_headers, test_patient: Patient
) -> None:
    """Companion without name/relationship and time_to < time_from return 422."""
    pid = str(test_patient.id)

    # Companion missing name
    r1 = await client.post(
        "/api/v1/documents",
        headers=auth_headers,
        json={
            "patient_id": pid,
            "document_type": "attendance_certificate",
            "title": "Justificante",
            "content": {
                "date": "2026-12-30",
                "attended_by": "companion",
                "companion_name": "   ",
                "companion_relationship": "madre",
            },
        },
    )
    assert r1.status_code == 422

    # Companion missing relationship
    r2 = await client.post(
        "/api/v1/documents",
        headers=auth_headers,
        json={
            "patient_id": pid,
            "document_type": "attendance_certificate",
            "title": "Justificante",
            "content": {
                "date": "2026-12-30",
                "attended_by": "companion",
                "companion_name": "Madre Demo Ejemplo",
                "companion_relationship": "",
            },
        },
    )
    assert r2.status_code == 422

    # time_to < time_from
    r3 = await client.post(
        "/api/v1/documents",
        headers=auth_headers,
        json={
            "patient_id": pid,
            "document_type": "attendance_certificate",
            "title": "Justificante",
            "content": {
                "date": "2026-12-30",
                "time_from": "11:00",
                "time_to": "10:00",
                "attended_by": "patient",
            },
        },
    )
    assert r3.status_code == 422

    # Only time_from without time_to
    r4 = await client.post(
        "/api/v1/documents",
        headers=auth_headers,
        json={
            "patient_id": pid,
            "document_type": "attendance_certificate",
            "title": "Justificante",
            "content": {
                "date": "2026-12-30",
                "time_from": "10:00",
                "attended_by": "patient",
            },
        },
    )
    assert r4.status_code == 422


# ---------------------------------------------------------------------------
# PDF rendering: doctor license vs clinic license, HTML escaping, locales
# ---------------------------------------------------------------------------


def _sample_clinic(*, clinic_reg: str = "CLINIC-99999") -> Clinic:
    return Clinic(
        id=uuid4(),
        name="Clínica Demo",
        tax_id="B00000000",
        phone="900 000 000",
        email="info@ejemplo.invalid",
        address={"street": "Calle Demo 1", "postal_code": "28000", "city": "Madrid"},
        settings={"documents": {"letterhead": {"registration_number": clinic_reg}}},
        timezone="Europe/Madrid",
        currency="EUR",
    )


def _sample_patient() -> Patient:
    return Patient(
        id=uuid4(),
        clinic_id=uuid4(),
        first_name="Marta",
        last_name="Demo Ejemplo",
        national_id="00000000T",
        date_of_birth=date(1992, 4, 15),
    )


def test_pdf_uses_doctor_license_not_clinic_and_omits_when_missing() -> None:
    clinic = _sample_clinic(clinic_reg="CLINIC-99999")
    patient = _sample_patient()

    # With doctor license
    doc_with_lic = GeneratedDocument(
        id=uuid4(),
        clinic_id=clinic.id,
        patient_id=patient.id,
        document_type="treatment_report",
        title="Informe",
        status="draft",
        content={
            "treatment": "Exodoncia",
            "tooth": "3.6",
            "reason": "presenta una caries extensa",
            "in_orthodontics": True,
            "doctor_name": "Dra. Laura Demo",
            "doctor_license": "28/12345",
            "reviewed": True,
        },
        created_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
    )
    html_with = DocumentPDFService._generate_html(doc_with_lic, clinic, patient, "es", "")
    assert "28/12345" in html_with
    assert "Nº colegiado" in html_with
    assert "CLINIC-99999" not in html_with
    assert "en tratamiento de ortodoncia" in html_with
    assert "BORRADOR" not in html_with
    # Same sentence for any catalog name: no article, lower-case after the colon.
    assert "necesita el siguiente tratamiento: exodoncia (pieza <strong>3.6</strong>)" in html_with

    # Without doctor license and unreviewed draft
    doc_no_lic = GeneratedDocument(
        id=uuid4(),
        clinic_id=clinic.id,
        patient_id=patient.id,
        document_type="treatment_report",
        title="Informe",
        status="draft",
        content={
            "treatment": "Higiene bucodental",
            "tooth": "",
            "reason": "mantenimiento periodontal",
            "in_orthodontics": False,
            "doctor_name": "Dr. Sin Colegiado",
            "doctor_license": "",
            "reviewed": False,
        },
        created_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
    )
    html_no_lic = DocumentPDFService._generate_html(doc_no_lic, clinic, patient, "es", "")
    assert "Dr. Sin Colegiado" in html_no_lic
    assert "Nº colegiado" not in html_no_lic
    assert "CLINIC-99999" not in html_no_lic
    assert "BORRADOR · pendiente de revisión" in html_no_lic


def test_pdf_treatment_name_keeps_acronyms_and_en_phrasing() -> None:
    clinic = _sample_clinic()
    patient = _sample_patient()
    doc = GeneratedDocument(
        id=uuid4(),
        clinic_id=clinic.id,
        patient_id=patient.id,
        document_type="treatment_report",
        title="Informe",
        status="draft",
        content={"treatment": "TAC dental", "tooth": "", "reason": "", "reviewed": True},
        created_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
    )
    es = DocumentPDFService._generate_html(doc, clinic, patient, "es", "")
    assert "necesita el siguiente tratamiento: TAC dental." in es
    en = DocumentPDFService._generate_html(doc, clinic, patient, "en", "")
    assert "requires the following treatment: TAC dental." in en


def test_pdf_attendance_certificate_and_html_escaping_and_locale_fallback() -> None:
    clinic = _sample_clinic(clinic_reg="CLINIC-99999")
    patient = _sample_patient()

    doc = GeneratedDocument(
        id=uuid4(),
        clinic_id=clinic.id,
        patient_id=patient.id,
        document_type="attendance_certificate",
        title="Justificante",
        status="generated",
        content={
            "addressee": "<script>alert('xss')</script>",
            "date": "2026-12-30",
            "time_from": "10:04",
            "time_to": "10:52",
            "attended_by": "companion",
            "companion_name": "<b>Madre</b> Demo",
            "companion_relationship": "madre",
        },
        created_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
    )
    html_es = DocumentPDFService._generate_html(doc, clinic, patient, "es", "")
    assert "CLINIC-99999" not in html_es
    assert "Nº colegiado" not in html_es
    assert "Recepción · sello de la clínica" in html_es
    assert "de 10:04 a 10:52 h" in html_es
    assert "<script>" not in html_es
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in html_es
    assert "&lt;b&gt;Madre&lt;/b&gt; Demo" in html_es
    # The companion is named, then the patient they accompanied.
    assert "</strong>, madre, acompañó a <strong>" in html_es

    # Non-es/en locale (fr) falls back to English phrasing
    html_fr = DocumentPDFService._generate_html(doc, clinic, patient, "fr", "")
    assert "Certificate of attendance" in html_fr
    assert "from 10:04 to 10:52" in html_fr
    assert "Reception · clinic stamp" in html_fr


# ---------------------------------------------------------------------------
# Permissions (receptionist attendance.write), multi-tenant, and activity journal
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_receptionist_permissions_and_isolation(
    client, db_session: AsyncSession, auth_headers, test_clinic: Clinic, test_patient: Patient
) -> None:
    """Receptionist can only create/edit-draft/generate/download/list attendance_certificate."""
    pid = str(test_patient.id)

    # Admin creates a clinical report
    clin_res = await client.post(
        "/api/v1/documents",
        headers=auth_headers,
        json={
            "patient_id": pid,
            "document_type": "treatment_report",
            "title": "Informe clínico",
            "content": {"treatment": "Exodoncia", "tooth": "3.6", "reviewed": True},
        },
    )
    assert clin_res.status_code == 201
    clin_id = clin_res.json()["data"]["id"]

    # Create a receptionist user in the same clinic
    _, recep_headers = await _make_user_headers(
        db_session, test_clinic, role="receptionist", email_prefix="recep"
    )

    # Receptionist cannot create clinical documents -> 403
    for forbidden_type in (
        "prescription",
        "medical_certificate",
        "referral",
        "radiology_request",
        "treatment_report",
        "treatment_summary",
    ):
        r = await client.post(
            "/api/v1/documents",
            headers=recep_headers,
            json={
                "patient_id": pid,
                "document_type": forbidden_type,
                "title": "No permitido",
                "content": {},
            },
        )
        assert r.status_code == 403, f"Expected 403 for {forbidden_type}"

    # Receptionist creates an attendance_certificate (companion)
    att_res = await client.post(
        "/api/v1/documents",
        headers=recep_headers,
        json={
            "patient_id": pid,
            "document_type": "attendance_certificate",
            "title": "Justificante de asistencia",
            "content": {
                "date": "2026-12-30",
                "time_from": "10:04",
                "time_to": "10:52",
                "attended_by": "companion",
                "companion_name": "Madre Demo Ejemplo",
                "companion_relationship": "madre",
            },
        },
    )
    assert att_res.status_code == 201
    att_id = att_res.json()["data"]["id"]

    # Receptionist can edit while draft
    patch_draft = await client.patch(
        f"/api/v1/documents/{att_id}",
        headers=recep_headers,
        json={"title": "Justificante de asistencia (actualizado)"},
    )
    assert patch_draft.status_code == 200

    # Receptionist can generate and download the attendance certificate
    gen_res = await client.post(
        "/api/v1/documents/generate?locale=es",
        headers=recep_headers,
        json={"document_id": att_id},
    )
    assert gen_res.status_code == 200
    assert gen_res.json()["data"]["status"] == "generated"

    dl_res = await client.get(f"/api/v1/documents/{att_id}/download", headers=recep_headers)
    assert dl_res.status_code == 200
    assert dl_res.headers["content-type"] == "application/pdf"

    # Receptionist CANNOT edit after generated (only while draft) -> 403
    patch_after = await client.patch(
        f"/api/v1/documents/{att_id}",
        headers=recep_headers,
        json={"title": "Intento tras generar"},
    )
    assert patch_after.status_code == 403

    # Receptionist CANNOT delete -> 403
    del_res = await client.delete(f"/api/v1/documents/{att_id}", headers=recep_headers)
    assert del_res.status_code == 403

    # Receptionist listing ONLY sees attendance_certificate, never treatment_report
    list_res = await client.get("/api/v1/documents", headers=recep_headers)
    assert list_res.status_code == 200
    listed = list_res.json()["data"]
    assert len(listed) == 1
    assert listed[0]["id"] == att_id
    assert listed[0]["document_type"] == "attendance_certificate"

    # Filtering by another type -> 403
    list_other = await client.get(
        "/api/v1/documents?document_type=treatment_report", headers=recep_headers
    )
    assert list_other.status_code == 403

    # Accessing clinical document by ID, patch, generate, download -> 403
    assert (
        await client.get(f"/api/v1/documents/{clin_id}", headers=recep_headers)
    ).status_code == 403
    assert (
        await client.patch(
            f"/api/v1/documents/{clin_id}", headers=recep_headers, json={"title": "x"}
        )
    ).status_code == 403
    assert (
        await client.post(
            "/api/v1/documents/generate", headers=recep_headers, json={"document_id": clin_id}
        )
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/documents/{clin_id}/download", headers=recep_headers)
    ).status_code == 403

    # Activity journal must NOT store companion_name / document content
    journal_rows = (
        (
            await db_session.execute(
                select(ActivityJournalEntry).where(ActivityJournalEntry.clinic_id == test_clinic.id)
            )
        )
        .scalars()
        .all()
    )
    for row in journal_rows:
        serialized = str(getattr(row, "metadata_", None) or getattr(row, "details", None) or "")
        assert "Madre Demo Ejemplo" not in serialized

    # Multi-tenant isolation: user in another clinic sees nothing and gets 404
    other_clinic = Clinic(
        id=uuid4(),
        name="Otra Clínica Demo",
        tax_id="B99999999",
        timezone="Europe/Madrid",
        currency="EUR",
    )
    db_session.add(other_clinic)
    await db_session.flush()
    _, other_headers = await _make_user_headers(
        db_session, other_clinic, role="admin", email_prefix="other"
    )

    other_list = await client.get("/api/v1/documents", headers=other_headers)
    assert other_list.status_code == 200
    assert other_list.json()["total"] == 0
    assert (
        await client.get(f"/api/v1/documents/{att_id}", headers=other_headers)
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/documents/{att_id}/download", headers=other_headers)
    ).status_code == 404


def test_documents_menu_entry_visible_with_either_permission() -> None:
    """The /documents entry shows for documents.read OR documents.attendance.write only."""
    from app.core.plugins.router import _nav_visible
    from app.modules.documents import DocumentsModule

    nav = DocumentsModule.manifest["frontend"]["navigation"]
    item = next(i for i in nav if i["to"] == "/documents")
    assert "permission" not in item
    assert _nav_visible(item, ["documents.read"])
    assert _nav_visible(item, ["documents.attendance.write"])
    assert _nav_visible(item, ["*"])
    assert not _nav_visible(item, ["documents.write"])
    assert not _nav_visible(item, ["patients.read"])
    assert not _nav_visible(item, [])


def test_patient_report_pdf_uses_budget_style_and_only_inline_logos() -> None:
    """Same look as quotes/invoices; a remote logo URL is never fetched."""
    clinic = _sample_clinic()
    patient = _sample_patient()
    doc = GeneratedDocument(
        id=uuid4(),
        clinic_id=clinic.id,
        patient_id=patient.id,
        document_type="attendance_certificate",
        title="Justificante",
        status="generated",
        content={"date": "2026-12-30", "attended_by": "patient"},
        created_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
        updated_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
    )
    clinic.settings = {"documents": {"letterhead": {"logo": "https://example.invalid/logo.png"}}}
    html = DocumentPDFService._generate_html(doc, clinic, patient, "es", "")
    assert "example.invalid" not in html
    assert "'Noto Sans'" in html and "#126d77" in html and "#e8896a" in html
    assert "<span>asistencia</span>" in html

    inline = "data:image/png;base64,iVBORw0KGgo="
    clinic.settings = {"documents": {"letterhead": {"logo": inline}}}
    html = DocumentPDFService._generate_html(doc, clinic, patient, "es", "")
    assert f'src="{inline}"' in html


def test_patient_report_free_text_body_replaces_generated_wording() -> None:
    clinic = _sample_clinic()
    patient = _sample_patient()
    for doc_type, content in (
        ("treatment_report", {"treatment": "Exodoncia", "reviewed": True}),
        ("treatment_summary", {"items": [], "reviewed": True}),
        ("attendance_certificate", {"date": "2026-12-30", "attended_by": "patient"}),
    ):
        doc = GeneratedDocument(
            id=uuid4(),
            clinic_id=clinic.id,
            patient_id=patient.id,
            document_type=doc_type,
            title="Informe",
            status="generated",
            content={**content, "body": "Primera línea <b>x</b>\nsegunda.\n\nOtro párrafo."},
            created_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
            updated_at=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
        )
        html = DocumentPDFService._generate_html(doc, clinic, patient, "es", "")
        assert "<p>Primera línea &lt;b&gt;x&lt;/b&gt;<br>segunda.</p>" in html
        assert "<p>Otro párrafo.</p>" in html
        assert "necesita el siguiente" not in html
        assert "Y para que conste" not in html
        # Blank body keeps the generated wording.
        doc.content = {**content, "body": "   "}
        html = DocumentPDFService._generate_html(doc, clinic, patient, "es", "")
        assert "Y para que conste" in html


def test_attendance_schema_accepts_body_but_still_forbids_clinical_fields() -> None:
    from pydantic import ValidationError

    from app.modules.documents.schemas import normalize_content

    ok = normalize_content("attendance_certificate", {"date": "2026-12-30", "body": "Texto"})
    assert ok["body"] == "Texto"
    with pytest.raises(ValidationError):
        normalize_content("attendance_certificate", {"date": "2026-12-30", "diagnosis": "x"})
