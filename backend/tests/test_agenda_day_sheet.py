"""Daily sheet (agenda): rows, optional blocks, permissions, PDF, print record."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.service import create_access_token, hash_password
from app.modules.activity_journal.models import ActivityJournalEntry
from app.modules.agenda.day_sheet_pdf import DaySheetPDFService
from app.modules.agenda.models import Appointment, Cabinet
from app.modules.clinical_notes.models import ClinicalNote
from app.modules.odontogram.models import Treatment
from app.modules.orthodontics.day_sheet_provider import instalment_text
from app.modules.orthodontics.models import OrthoCase
from app.modules.patients.models import Patient
from app.modules.treatment_plan.models import (
    PlannedTreatmentItem,
    PlannedTreatmentItemSession,
    TreatmentPlan,
)

DAY = date(2027, 1, 5)  # a Tuesday; Madrid is UTC+1 in January


def local(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 1, 5, hour, minute, tzinfo=UTC) - timedelta(hours=1)


async def _user(db: AsyncSession, first: str, last: str) -> User:
    user = User(
        email=f"{uuid4().hex[:8]}@example.test",
        password_hash=hash_password("TestPass1234"),
        first_name=first,
        last_name=last,
    )
    db.add(user)
    await db.flush()
    return user


async def _role_headers(db: AsyncSession, clinic: Clinic, role: str) -> dict[str, str]:
    user = await _user(db, role.title(), "Tester")
    db.add(ClinicMembership(user_id=user.id, clinic_id=clinic.id, role=role))
    await db.commit()
    return {
        "Authorization": f"Bearer {create_access_token(user.id, token_version=user.token_version)}"
    }


async def _patient(
    db: AsyncSession, clinic: Clinic, first: str, last: str, born: date | None = None
):
    patient = Patient(
        id=uuid4(), clinic_id=clinic.id, first_name=first, last_name=last, date_of_birth=born
    )
    db.add(patient)
    await db.flush()
    return patient


async def _appt(
    db: AsyncSession,
    clinic: Clinic,
    pro: User,
    patient: Patient,
    start: datetime,
    minutes: int = 30,
    *,
    status: str = "scheduled",
    treatment_type: str | None = None,
) -> Appointment:
    cabinet = (
        (await db.execute(select(Cabinet).where(Cabinet.clinic_id == clinic.id))).scalars().first()
    )
    appointment = Appointment(
        id=uuid4(),
        clinic_id=clinic.id,
        patient_id=patient.id,
        professional_id=pro.id,
        cabinet_id=cabinet.id,
        cabinet=cabinet.name,
        start_time=start,
        end_time=start + timedelta(minutes=minutes),
        treatment_type=treatment_type,
        status=status,
    )
    db.add(appointment)
    await db.flush()
    return appointment


def _url(pro: User, fields: str = "") -> str:
    return f"/api/v1/agenda/day-sheet?date={DAY}&professional_id={pro.id}&fields={fields}&lang=es"


@pytest.mark.asyncio
async def test_rows_gaps_cancelled_and_other_clinic(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic, db_session: AsyncSession
):
    pro = await _user(db_session, "Marta", "Ejemplo")
    ana = await _patient(db_session, test_clinic, "Ana", "Prueba", date(1992, 6, 1))
    luis = await _patient(db_session, test_clinic, "Luis", "Demo")
    await _appt(db_session, test_clinic, pro, ana, local(8, 30), 45, treatment_type="Revisión")
    await _appt(db_session, test_clinic, pro, luis, local(10, 0), 30, status="cancelled")
    await _appt(db_session, test_clinic, pro, luis, local(11, 0), 30)
    # Same professional id in another clinic must never appear.
    other = Clinic(id=uuid4(), name="Otra", tax_id="B22222222", address={}, settings={})
    db_session.add(other)
    await db_session.flush()
    stranger = await _patient(db_session, other, "Zeta", "Ajena")
    db_session.add(Cabinet(id=uuid4(), clinic_id=other.id, name="G", color="#000000"))
    await db_session.flush()
    await _appt(db_session, other, pro, stranger, local(9, 0))
    await db_session.commit()

    r = await client.get(_url(pro), headers=auth_headers)
    assert r.status_code == 200, r.text
    sheet = r.json()["data"]
    (prof,) = sheet["professionals"]
    kinds = [row["kind"] for row in prof["rows"]]
    assert kinds == ["appointment", "gap", "appointment"]
    assert prof["appointment_count"] == 2
    first = prof["rows"][0]
    assert first["patient_name"] == "Ana Prueba"
    assert first["treatments"] == ["Revisión"]
    assert first["age"] == 34
    assert prof["rows"][1]["duration_minutes"] == 105
    assert "Zeta" not in r.text and sheet["fields"] == []
    assert sheet["print_recorded"] is True  # journal mounted in tests


@pytest.mark.asyncio
async def test_notes_only_from_the_appointment(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic, db_session: AsyncSession
):
    pro = await _user(db_session, "Marta", "Ejemplo")
    ana = await _patient(db_session, test_clinic, "Ana", "Prueba")
    appt = await _appt(db_session, test_clinic, pro, ana, local(9))
    db_session.add_all(
        [
            ClinicalNote(
                clinic_id=test_clinic.id,
                note_type="appointment_clinical",
                owner_type="appointment",
                owner_id=appt.id,
                body="Viene con su hija " + "x" * 200,
                author_id=pro.id,
            ),
            ClinicalNote(
                clinic_id=test_clinic.id,
                note_type="administrative",
                owner_type="patient",
                owner_id=ana.id,
                body="DEBE 50 ABONA 20",
                author_id=pro.id,
            ),
        ]
    )
    await db_session.commit()
    r = await client.get(_url(pro, "notes"), headers=auth_headers)
    assert r.status_code == 200, r.text
    lines = r.json()["data"]["professionals"][0]["rows"][0]["extras"]["notes"]
    assert len(lines) == 1 and lines[0]["text"].startswith("Viene con su hija")
    assert len(lines[0]["text"]) <= 140
    assert "DEBE" not in r.text


@pytest.mark.asyncio
async def test_last_treatment_flags_migrated_history(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic, db_session: AsyncSession
):
    pro = await _user(db_session, "Marta", "Ejemplo")
    ana = await _patient(db_session, test_clinic, "Ana", "Prueba")
    luis = await _patient(db_session, test_clinic, "Luis", "Demo")
    for patient, source, when in (
        (ana, "migration_import", local(12) - timedelta(days=40)),
        (luis, "odontogram", local(12) - timedelta(days=10)),
    ):
        db_session.add(
            Treatment(
                id=uuid4(),
                clinic_id=test_clinic.id,
                patient_id=patient.id,
                clinical_type="filling_composite",
                scope="global_mouth",
                status="performed",
                recorded_at=when,
                performed_at=when,
                source_module=source,
            )
        )
    # Performed AFTER the sheet's day (and a plan) must not count as "last".
    db_session.add(
        Treatment(
            id=uuid4(),
            clinic_id=test_clinic.id,
            patient_id=luis.id,
            clinical_type="crown",
            scope="global_mouth",
            status="performed",
            recorded_at=local(12) + timedelta(days=3),
            performed_at=local(12) + timedelta(days=3),
        )
    )
    await _appt(db_session, test_clinic, pro, ana, local(9))
    await _appt(db_session, test_clinic, pro, luis, local(10))
    await db_session.commit()
    r = await client.get(_url(pro, "last_treatment"), headers=auth_headers)
    assert r.status_code == 200, r.text
    rows = r.json()["data"]["professionals"][0]["rows"]
    ana_line = rows[0]["extras"]["last_treatment"][0]
    luis_line = rows[-1]["extras"]["last_treatment"][0]
    assert ana_line["approximate"] is True and luis_line["approximate"] is False
    assert luis_line["text"].startswith("26/12/2026")


@pytest.mark.asyncio
async def test_ortho_counts_sessions_of_the_linked_line(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic, db_session: AsyncSession
):
    pro = await _user(db_session, "Marta", "Ejemplo")
    ana = await _patient(db_session, test_clinic, "Ana", "Prueba")
    luis = await _patient(db_session, test_clinic, "Luis", "SinVinculo")
    plan = TreatmentPlan(
        id=uuid4(),
        clinic_id=test_clinic.id,
        patient_id=ana.id,
        plan_number="P-1",
        status="active",
        created_by=pro.id,
    )
    tr = Treatment(
        id=uuid4(),
        clinic_id=test_clinic.id,
        patient_id=ana.id,
        clinical_type="orthodontics",
        scope="global_mouth",
        status="planned",
        recorded_at=local(8),
    )
    db_session.add_all([plan, tr])
    await db_session.flush()
    item = PlannedTreatmentItem(
        id=uuid4(),
        clinic_id=test_clinic.id,
        treatment_plan_id=plan.id,
        treatment_id=tr.id,
        sequence_order=0,
    )
    db_session.add(item)
    await db_session.flush()
    for n in range(1, 19):
        db_session.add(
            PlannedTreatmentItemSession(
                plan_item_id=item.id,
                sequence=n,
                amount=85,
                status="completed" if n <= 9 else ("cancelled" if n == 18 else "pending"),
            )
        )
    db_session.add(
        OrthoCase(
            clinic_id=test_clinic.id,
            patient_id=ana.id,
            appliance_type="brackets",
            status="active",
            start_date=date(2026, 1, 1),
            plan_item_id=item.id,
        )
    )
    db_session.add(  # case without link: nothing is printed
        OrthoCase(
            clinic_id=test_clinic.id,
            patient_id=luis.id,
            appliance_type="brackets",
            status="active",
            start_date=date(2026, 1, 1),
        )
    )
    await _appt(db_session, test_clinic, pro, ana, local(9))
    await _appt(db_session, test_clinic, pro, luis, local(10))
    await db_session.commit()
    r = await client.get(_url(pro, "ortho"), headers=auth_headers)
    assert r.status_code == 200, r.text
    rows = r.json()["data"]["professionals"][0]["rows"]
    assert rows[0]["extras"]["ortho"] == [
        {"text": "cuota 9 de 17 hechas (toca la 10)", "approximate": False}
    ]
    assert rows[-1]["extras"]["ortho"] == []


def test_instalment_wording():
    assert instalment_text(14, 15, finished_visit=False, lang="es").endswith("(toca la última)")
    assert instalment_text(9, 18, finished_visit=True, lang="es") == "cuota 9 de 18 hechas"
    assert (
        instalment_text(9, 18, finished_visit=False, lang="en")
        == "instalment 9 of 18 done (next: 10)"
    )


@pytest.mark.asyncio
async def test_role_without_permission_cannot_force_a_block(
    client: AsyncClient, test_clinic: Clinic, db_session: AsyncSession, monkeypatch
):
    pro = await _user(db_session, "Marta", "Ejemplo")
    ana = await _patient(db_session, test_clinic, "Ana", "Prueba")
    await _appt(db_session, test_clinic, pro, ana, local(9))
    desk = await _role_headers(db_session, test_clinic, "receptionist")

    info = (await client.get("/api/v1/agenda/day-sheet/fields", headers=desk)).json()["data"]
    allowed = {f["key"]: f["allowed"] for f in info}
    assert allowed == {"notes": True, "last_treatment": False, "ortho": True}

    # Forged request for a block the role cannot see on screen: refused, no data.
    r = await client.get(_url(pro, "last_treatment"), headers=desk)
    assert r.status_code == 403 and "odontogram.read" in r.text, r.text
    r = await client.get(_url(pro, "notes,last_treatment"), headers=desk)
    assert r.status_code == 403
    pdf = await client.get(
        f"/api/v1/agenda/day-sheet.pdf?date={DAY}&professional_id={pro.id}&fields=last_treatment",
        headers=desk,
    )
    assert pdf.status_code == 403 and not pdf.content.startswith(b"%PDF")
    # What the role may read still works.
    assert (await client.get(_url(pro, "notes"), headers=desk)).status_code == 200

    # The same holds for a block supplied by another module.
    import app.modules.agenda.day_sheet as ds

    real = ds.has_permission_for

    async def deny_ortho(db, clinic_id, role, permission):
        return (
            False
            if permission == "orthodontics.cases.read"
            else await real(db, clinic_id, role, permission)
        )

    monkeypatch.setattr(ds, "has_permission_for", deny_ortho)
    r = await client.get(_url(pro, "ortho"), headers=desk)
    assert r.status_code == 403 and "orthodontics.cases.read" in r.text, r.text


@pytest.mark.asyncio
async def test_unknown_field_and_unauthenticated(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic, db_session: AsyncSession
):
    pro = await _user(db_session, "Marta", "Ejemplo")
    await db_session.commit()
    assert (await client.get(_url(pro, "phone"), headers=auth_headers)).status_code == 422
    assert (await client.get(_url(pro))).status_code in (401, 403)


@pytest.mark.asyncio
async def test_pdf_is_a_pdf_and_printing_is_recorded(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic, db_session: AsyncSession
):
    pro = await _user(db_session, "Marta", "Ejemplo")
    ana = await _patient(db_session, test_clinic, "Ana", "Prueba")
    await _appt(db_session, test_clinic, pro, ana, local(9))
    await db_session.commit()
    r = await client.get(
        f"/api/v1/agenda/day-sheet.pdf?date={DAY}&professional_id={pro.id}&fields=notes,last_treatment",
        headers=auth_headers,
    )
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert r.headers["cache-control"] == "no-store"
    rows = (
        (
            await db_session.execute(
                select(ActivityJournalEntry).where(
                    ActivityJournalEntry.event_type == "agenda.day_sheet_printed"
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    payload = rows[0].payload
    assert payload["fields"] == ["notes", "last_treatment"] and payload["appointment_count"] == 1
    assert payload["date"] == "2027-01-05" and rows[0].actor_id is not None
    assert "Ana" not in str(payload)  # no patient data in the record


def _fake_sheet(count: int):
    from app.modules.agenda.day_sheet import DaySheet, DaySheetProfessional, DaySheetRow

    rows = [
        DaySheetRow(
            kind="appointment",
            start=local(8) + timedelta(minutes=30 * i),
            end=local(8) + timedelta(minutes=30 * i + 25),
            duration_minutes=25,
            patient_name=f"Paciente Inventado {i}",
            age=30 + i % 9,
            treatments=["Obturación 36"],
            extras={
                "notes": [{"text": "Nota de prueba", "approximate": False}],
                "last_treatment": [{"text": "12/11/2026 · Limpieza", "approximate": i % 2 == 0}],
            },
        )
        for i in range(count)
    ]
    return DaySheet(
        date=DAY,
        fields=["notes", "last_treatment"],
        professionals=[
            DaySheetProfessional(
                professional_id=uuid4(),
                name="Dra. Marta Ejemplo",
                rows=rows,
                appointment_count=count,
            )
        ],
    )


def test_long_day_flows_to_a_second_page_with_header_and_footer():
    from types import SimpleNamespace

    from weasyprint import HTML
    from weasyprint.urls import URLFetcher

    clinic = SimpleNamespace(
        name="Clínica Ejemplo",
        legal_name="Ejemplo S.L.",
        tax_id="B00000000",
        address={"street": "Calle Falsa 1"},
        phone="900",
        email="a@b.c",
        settings={},
    )
    html = DaySheetPDFService.generate_html(
        clinic,
        _fake_sheet(34),
        locale="es",
        printed_by="Cristina E.",
        printed_at=datetime(2027, 1, 4, 18, 42),
    )
    pages = HTML(string=html, url_fetcher=URLFetcher(allowed_protocols=("data",))).render().pages
    assert len(pages) >= 2
    assert html.count("CONFIDENCIAL · datos de salud") >= 2  # page header rule + closing note
    # Not an invoice: letterhead is the clinic name only, no fiscal/contact data anywhere.
    for fiscal in ("Ejemplo S.L.", "B00000000", "Calle Falsa", "900", "a@b.c", "NIF"):
        assert fiscal not in html
    assert "Clínica Ejemplo" in html
    assert "Dato migrado del programa anterior" in html


@pytest.mark.asyncio
async def test_scheduled_treatment_can_be_left_out(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic, db_session: AsyncSession
):
    pro = await _user(db_session, "Marta", "Ejemplo")
    ana = await _patient(db_session, test_clinic, "Ana", "Prueba", date(1992, 6, 1))
    await _appt(db_session, test_clinic, pro, ana, local(8, 30), 45, treatment_type="Revisión")
    await db_session.commit()

    shown = (await client.get(_url(pro), headers=auth_headers)).json()["data"]
    assert shown["show_treatment"] is True
    assert shown["professionals"][0]["rows"][0]["treatments"] == ["Revisión"]

    r = await client.get(_url(pro) + "&treatment=false", headers=auth_headers)
    assert r.status_code == 200, r.text
    hidden = r.json()["data"]
    assert hidden["show_treatment"] is False
    assert hidden["professionals"][0]["rows"][0]["treatments"] == []
    assert "Revisión" not in r.text

    pdf = await client.get(
        f"/api/v1/agenda/day-sheet.pdf?date={DAY}&professional_id={pro.id}&treatment=false",
        headers=auth_headers,
    )
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")


def test_pdf_without_treatment_column_and_without_footer_data():
    from types import SimpleNamespace

    clinic = SimpleNamespace(
        name="Clínica Ejemplo",
        legal_name="Ejemplo S.L.",
        tax_id="B00000000",
        address={"street": "Calle Falsa 1"},
        phone="900",
        email="a@b.c",
        settings={},
    )
    sheet = _fake_sheet(3).model_copy(update={"show_treatment": False})
    html = DaySheetPDFService.generate_html(
        clinic, sheet, locale="es", printed_by="X", printed_at=datetime(2027, 1, 4, 18, 42)
    )
    assert "Tratamiento programado" not in html
    assert "Gab." not in html  # the room is never printed
    assert 'class="footer"' not in html and "B00000000" not in html


@pytest.mark.asyncio
async def test_last_treatment_excludes_diagnostic_findings_and_falls_back_when_unnamed(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic, db_session: AsyncSession
):
    from app.modules.catalog.models import TreatmentCatalogItem, TreatmentCategory
    from app.modules.odontogram.models import Treatment

    pro = await _user(db_session, "Laura", "Ejemplo")
    ana = await _patient(db_session, test_clinic, "Ana", "Diagnostico", date(1990, 3, 10))
    await _appt(db_session, test_clinic, pro, ana, local(9, 0), 30)

    diag_cat = TreatmentCategory(
        clinic_id=test_clinic.id, key="diagnostico", names={"es": "Diagnóstico"}
    )
    db_session.add(diag_cat)
    await db_session.flush()
    diag_item = TreatmentCatalogItem(
        clinic_id=test_clinic.id,
        category_id=diag_cat.id,
        internal_code="DIAG-1",
        names={"es": "Caries oclusal"},
        default_price=0,
        pricing_strategy="flat",
        treatment_scope="tooth",
    )
    db_session.add(diag_item)
    await db_session.flush()

    # More recent diagnostic finding (both clinical_type=caries and category=diagnostico): must be skipped.
    db_session.add(
        Treatment(
            clinic_id=test_clinic.id,
            patient_id=ana.id,
            clinical_type="caries",
            scope="tooth",
            catalog_item_id=diag_item.id,
            status="performed",
            recorded_at=datetime(2027, 1, 2, 10, 0, tzinfo=UTC),
            performed_at=datetime(2027, 1, 2, 10, 0, tzinfo=UTC),
        )
    )
    # Earlier real performed treatment without catalog item: must be selected with fallback name.
    real_tr = Treatment(
        clinic_id=test_clinic.id,
        patient_id=ana.id,
        clinical_type="filling_composite",
        scope="global_mouth",
        catalog_item_id=None,
        status="performed",
        recorded_at=datetime(2026, 12, 15, 10, 0, tzinfo=UTC),
        performed_at=datetime(2026, 12, 15, 10, 0, tzinfo=UTC),
    )
    db_session.add(real_tr)
    await db_session.commit()

    res = await client.get(_url(pro, "last_treatment"), headers=auth_headers)
    assert res.status_code == 200, res.text
    lines = res.json()["data"]["professionals"][0]["rows"][0]["extras"]["last_treatment"]
    assert len(lines) == 1
    assert "Caries" not in lines[0]["text"]
    assert "Filling composite" in lines[0]["text"]


@pytest.mark.asyncio
async def test_day_sheet_records_patient_access_for_notes_and_odontogram(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic, db_session: AsyncSession
):
    from sqlalchemy import select

    from app.core.patient_access import PatientAccessLog
    from app.modules.clinical_notes.models import NOTE_OWNER_APPOINTMENT, ClinicalNote
    from app.modules.odontogram.models import Treatment

    pro = await _user(db_session, "Carlos", "Ejemplo")
    ana = await _patient(db_session, test_clinic, "Ana", "Auditoria", date(1985, 5, 5))
    appt = await _appt(db_session, test_clinic, pro, ana, local(10, 0), 30)
    db_session.add(
        ClinicalNote(
            clinic_id=test_clinic.id,
            note_type="appointment_clinical",
            owner_type=NOTE_OWNER_APPOINTMENT,
            owner_id=appt.id,
            body="Revisar sensibilidad",
            author_id=pro.id,
        )
    )
    db_session.add(
        Treatment(
            clinic_id=test_clinic.id,
            patient_id=ana.id,
            clinical_type="crown",
            scope="tooth",
            catalog_item_id=None,
            status="performed",
            recorded_at=datetime(2026, 12, 10, 10, 0, tzinfo=UTC),
            performed_at=datetime(2026, 12, 10, 10, 0, tzinfo=UTC),
        )
    )
    await db_session.commit()

    before = {row.id for row in (await db_session.execute(select(PatientAccessLog))).scalars()}
    res = await client.get(_url(pro, "notes,last_treatment"), headers=auth_headers)
    assert res.status_code == 200, res.text
    after = [
        row
        for row in (await db_session.execute(select(PatientAccessLog))).scalars()
        if row.id not in before
    ]
    assert sorted((row.patient_id, row.resource, row.action) for row in after) == [
        (ana.id, "clinical_notes", "view"),
        (ana.id, "odontogram", "view"),
    ]

    pdf = await client.get(
        f"/api/v1/agenda/day-sheet.pdf?date={DAY}&professional_id={pro.id}&fields=notes,last_treatment",
        headers=auth_headers,
    )
    assert pdf.status_code == 200, pdf.text
    downloads = [
        row
        for row in (await db_session.execute(select(PatientAccessLog))).scalars()
        if row.id not in before and row.action == "download"
    ]
    assert sorted((row.patient_id, row.resource) for row in downloads) == [
        (ana.id, "clinical_notes"),
        (ana.id, "odontogram"),
    ]


def test_day_sheet_pdf_labels_cover_all_pdf_locales():
    from app.core.pdf_locales import PDF_LOCALES, RTL_LOCALES
    from app.modules.agenda.day_sheet_pdf import _LABELS

    english_keys = set(_LABELS["en"])
    for locale in PDF_LOCALES:
        assert locale in _LABELS, locale
        assert set(_LABELS[locale]) == english_keys, locale
        if locale != "en":
            assert _LABELS[locale] != _LABELS["en"], f"{locale} duplicates English"

    from types import SimpleNamespace

    clinic = SimpleNamespace(name="Clinic", settings={})
    for locale in RTL_LOCALES:
        html = DaySheetPDFService.generate_html(
            clinic,
            _fake_sheet(1),
            locale=locale,
            printed_by="X",
            printed_at=datetime(2027, 1, 4, 9, 0),
        )
        assert 'dir="rtl"' in html
