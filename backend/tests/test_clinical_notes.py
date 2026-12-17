"""Smoke tests for the clinical_notes module (issue #60).

Covers the four note_type pairings, the recent feed for the patient summary
tab, the type/owner matrix CHECK rejection and the per-treatment endpoint.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.modules.agenda.models import Appointment
from app.modules.agenda.service import AppointmentService
from app.modules.odontogram.models import Treatment


async def _seed_clinic_and_patient(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict[str, str]
) -> dict:
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]

    clinic = Clinic(
        id=uuid4(),
        name="Notes Clinic",
        tax_id="B22222222",
        address={"street": "x", "city": "y"},
        settings={"slot_duration_min": 15},
    )
    db_session.add(clinic)
    await db_session.flush()
    db_session.add(
        ClinicMembership(id=uuid4(), user_id=user_id, clinic_id=clinic.id, role="dentist")
    )
    await db_session.commit()

    patient_resp = await client.post(
        "/api/v1/patients",
        headers=auth_headers,
        json={"first_name": "Ana", "last_name": "García", "phone": "+34699111222"},
    )
    return {"clinic_id": str(clinic.id), "patient_id": patient_resp.json()["data"]["id"]}


async def _seed_treatment(db_session: AsyncSession, clinic_id, patient_id) -> str:
    """Seed a minimal Treatment row tied to a patient — represents a tooth
    finding diagnosed in the odontogram. Notes attach to its id."""
    treatment = Treatment(
        id=uuid4(),
        clinic_id=clinic_id,
        patient_id=patient_id,
        clinical_type="caries",
        scope="tooth",
        status="existing",
        recorded_at=datetime.now(UTC),
        source_module="odontogram",
    )
    db_session.add(treatment)
    await db_session.commit()
    return str(treatment.id)


@pytest.mark.asyncio
async def test_create_administrative_note(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession
):
    ctx = await _seed_clinic_and_patient(db_session, client, auth_headers)

    resp = await client.post(
        "/api/v1/clinical_notes/notes",
        headers=auth_headers,
        json={
            "note_type": "administrative",
            "owner_type": "patient",
            "owner_id": ctx["patient_id"],
            "body": "Patient called complaining of tooth pain",
        },
    )
    assert resp.status_code == 201, resp.text
    note = resp.json()["data"]
    assert note["note_type"] == "administrative"
    assert note["owner_type"] == "patient"
    assert note["tooth_number"] is None


@pytest.mark.asyncio
async def test_create_diagnosis_note_with_tooth(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession
):
    ctx = await _seed_clinic_and_patient(db_session, client, auth_headers)
    resp = await client.post(
        "/api/v1/clinical_notes/notes",
        headers=auth_headers,
        json={
            "note_type": "diagnosis",
            "owner_type": "patient",
            "owner_id": ctx["patient_id"],
            "tooth_number": 47,
            "body": "Deep caries on 47",
        },
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["data"]["tooth_number"] == 47


@pytest.mark.asyncio
async def test_create_treatment_note_attaches_to_treatment_id(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession
):
    ctx = await _seed_clinic_and_patient(db_session, client, auth_headers)
    treatment_id = await _seed_treatment(db_session, ctx["clinic_id"], ctx["patient_id"])

    resp = await client.post(
        "/api/v1/clinical_notes/notes",
        headers=auth_headers,
        json={
            "note_type": "treatment",
            "owner_type": "treatment",
            "owner_id": treatment_id,
            "body": "Filling was deep — may need endodontics",
        },
    )
    assert resp.status_code == 201, resp.text
    note = resp.json()["data"]
    assert note["owner_type"] == "treatment"
    assert note["owner_id"] == treatment_id

    # Same note shows up via the per-owner list and the patient recent feed.
    list_resp = await client.get(
        f"/api/v1/clinical_notes/notes?owner_type=treatment&owner_id={treatment_id}",
        headers=auth_headers,
    )
    assert list_resp.status_code == 200
    assert any(n["id"] == note["id"] for n in list_resp.json()["data"])

    recent = await client.get(
        f"/api/v1/clinical_notes/patients/{ctx['patient_id']}/recent",
        headers=auth_headers,
    )
    assert recent.status_code == 200
    bodies = [e["body"] for e in recent.json()["data"]]
    assert any("endodontics" in b for b in bodies)


@pytest.mark.asyncio
async def test_matrix_rejects_tooth_on_admin(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession
):
    ctx = await _seed_clinic_and_patient(db_session, client, auth_headers)
    resp = await client.post(
        "/api/v1/clinical_notes/notes",
        headers=auth_headers,
        json={
            "note_type": "administrative",
            "owner_type": "patient",
            "owner_id": ctx["patient_id"],
            "tooth_number": 47,
            "body": "should fail",
        },
    )
    # The schema-level validator catches the bad pairing as 422.
    assert resp.status_code == 422, resp.text


@pytest.mark.asyncio
async def test_matrix_rejects_diagnosis_on_treatment(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession
):
    ctx = await _seed_clinic_and_patient(db_session, client, auth_headers)
    treatment_id = await _seed_treatment(db_session, ctx["clinic_id"], ctx["patient_id"])
    resp = await client.post(
        "/api/v1/clinical_notes/notes",
        headers=auth_headers,
        json={
            "note_type": "diagnosis",
            "owner_type": "treatment",
            "owner_id": treatment_id,
            "body": "should fail",
        },
    )
    assert resp.status_code == 422, resp.text


@pytest.mark.asyncio
async def test_recent_feed_filters_by_type(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession
):
    ctx = await _seed_clinic_and_patient(db_session, client, auth_headers)

    # Two notes of different types
    await client.post(
        "/api/v1/clinical_notes/notes",
        headers=auth_headers,
        json={
            "note_type": "administrative",
            "owner_type": "patient",
            "owner_id": ctx["patient_id"],
            "body": "Admin",
        },
    )
    await client.post(
        "/api/v1/clinical_notes/notes",
        headers=auth_headers,
        json={
            "note_type": "diagnosis",
            "owner_type": "patient",
            "owner_id": ctx["patient_id"],
            "body": "Diag",
        },
    )

    only_admin = await client.get(
        f"/api/v1/clinical_notes/patients/{ctx['patient_id']}/recent?types=administrative",
        headers=auth_headers,
    )
    assert only_admin.status_code == 200
    rows = only_admin.json()["data"]
    assert all(r["note_type"] == "administrative" for r in rows)
    assert any(r["body"] == "Admin" for r in rows)


# ---------------------------------------------------------------------------
# Appointment-owner notes (clinical_notes cn_0003 + agenda ag_0005)
# ---------------------------------------------------------------------------


async def _seed_appointment(
    db_session: AsyncSession,
    clinic_id: UUID,
    patient_id: UUID,
    actor_id: UUID,
) -> Appointment:
    start = datetime(2026, 7, 1, 10, 0, tzinfo=UTC)
    apt = await AppointmentService.create_appointment(
        db_session,
        clinic_id,
        {
            "patient_id": patient_id,
            "professional_id": actor_id,
            "start_time": start,
            "end_time": start + timedelta(minutes=30),
        },
        created_by=actor_id,
    )
    await db_session.commit()
    return apt


@pytest.mark.asyncio
async def test_create_appointment_clinical_note(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession
):
    ctx = await _seed_clinic_and_patient(db_session, client, auth_headers)
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = UUID(me.json()["data"]["user"]["id"])
    apt = await _seed_appointment(
        db_session, UUID(ctx["clinic_id"]), UUID(ctx["patient_id"]), user_id
    )

    resp = await client.post(
        "/api/v1/clinical_notes/notes",
        headers=auth_headers,
        json={
            "note_type": "appointment_clinical",
            "owner_type": "appointment",
            "owner_id": str(apt.id),
            "body": "Patient reported pain in lower right molar",
        },
    )
    assert resp.status_code == 201, resp.text
    note = resp.json()["data"]
    assert note["note_type"] == "appointment_clinical"
    assert note["owner_type"] == "appointment"
    assert note["owner_id"] == str(apt.id)
    assert note["tooth_number"] is None


@pytest.mark.asyncio
async def test_create_appointment_administrative_note(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession
):
    ctx = await _seed_clinic_and_patient(db_session, client, auth_headers)
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = UUID(me.json()["data"]["user"]["id"])
    apt = await _seed_appointment(
        db_session, UUID(ctx["clinic_id"]), UUID(ctx["patient_id"]), user_id
    )

    resp = await client.post(
        "/api/v1/clinical_notes/notes",
        headers=auth_headers,
        json={
            "note_type": "appointment_administrative",
            "owner_type": "appointment",
            "owner_id": str(apt.id),
            "body": "Patient arrived 10 minutes late",
        },
    )
    assert resp.status_code == 201, resp.text


@pytest.mark.asyncio
async def test_appointment_note_resolves_to_patient_in_feed(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession
):
    ctx = await _seed_clinic_and_patient(db_session, client, auth_headers)
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = UUID(me.json()["data"]["user"]["id"])
    apt = await _seed_appointment(
        db_session, UUID(ctx["clinic_id"]), UUID(ctx["patient_id"]), user_id
    )

    await client.post(
        "/api/v1/clinical_notes/notes",
        headers=auth_headers,
        json={
            "note_type": "appointment_clinical",
            "owner_type": "appointment",
            "owner_id": str(apt.id),
            "body": "Visible in patient feed via appointment owner",
        },
    )

    recent = await client.get(
        f"/api/v1/clinical_notes/patients/{ctx['patient_id']}/recent",
        headers=auth_headers,
    )
    assert recent.status_code == 200
    bodies = [e["body"] for e in recent.json()["data"]]
    assert any("Visible in patient feed" in b for b in bodies)


@pytest.mark.asyncio
async def test_matrix_rejects_appointment_clinical_on_patient(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession
):
    ctx = await _seed_clinic_and_patient(db_session, client, auth_headers)
    resp = await client.post(
        "/api/v1/clinical_notes/notes",
        headers=auth_headers,
        json={
            "note_type": "appointment_clinical",
            "owner_type": "patient",
            "owner_id": ctx["patient_id"],
            "body": "should fail",
        },
    )
    assert resp.status_code == 422, resp.text


@pytest.mark.asyncio
async def test_appointment_owner_404_when_not_found(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession
):
    await _seed_clinic_and_patient(db_session, client, auth_headers)
    fake_id = str(uuid4())
    resp = await client.post(
        "/api/v1/clinical_notes/notes",
        headers=auth_headers,
        json={
            "note_type": "appointment_clinical",
            "owner_type": "appointment",
            "owner_id": fake_id,
            "body": "no appointment",
        },
    )
    assert resp.status_code == 404, resp.text


@pytest.mark.asyncio
async def test_appointment_response_no_legacy_notes_field(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession
):
    """ag_0005 dropped the column — the API must not expose ``notes`` anymore."""
    ctx = await _seed_clinic_and_patient(db_session, client, auth_headers)
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = UUID(me.json()["data"]["user"]["id"])
    apt = await _seed_appointment(
        db_session, UUID(ctx["clinic_id"]), UUID(ctx["patient_id"]), user_id
    )

    resp = await client.get(f"/api/v1/agenda/appointments/{apt.id}", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    assert "notes" not in resp.json()["data"]


def test_resolve_label_falls_back_to_any_locale():
    """Items created under a core-only locale (de/hu, #131/#275) must still label."""
    from app.modules.clinical_notes.service import _resolve_label

    assert _resolve_label({"de": "Wurzelbehandlung"}) == "Wurzelbehandlung"
    assert _resolve_label({"de": "Wurzelbehandlung", "es": "Endodoncia"}) == "Endodoncia"
    assert _resolve_label({"de": ""}) is None
    assert _resolve_label(None) is None


# ---------------------------------------------------------------------------
# Editing someone else's note (the admin-override path)
# ---------------------------------------------------------------------------


async def _note_by_another_user(db_session: AsyncSession, clinic_id, patient_id) -> tuple[str, str]:
    """A note authored by a *different* user, plus that author's id.

    The distinction is the whole point: a note you wrote yourself has its
    author in the session's identity map already, so the response builds
    with no database IO and the bug stays hidden.
    """
    from app.core.auth.models import User
    from app.modules.clinical_notes.models import ClinicalNote

    other = User(
        id=uuid4(),
        email=f"other-{uuid4().hex[:8]}@test.com",
        password_hash="x",
        first_name="Olivia",
        last_name="Other",
        is_active=True,
    )
    db_session.add(other)
    await db_session.flush()
    db_session.add(
        ClinicMembership(id=uuid4(), user_id=other.id, clinic_id=clinic_id, role="dentist")
    )
    note = ClinicalNote(
        id=uuid4(),
        clinic_id=clinic_id,
        note_type="administrative",
        owner_type="patient",
        owner_id=patient_id,
        body="Written by someone else",
        author_id=other.id,
    )
    db_session.add(note)
    await db_session.commit()
    return str(note.id), str(other.id)


@pytest.mark.asyncio
async def test_admin_can_edit_a_note_written_by_someone_else(
    client: AsyncClient,
    auth_headers: dict[str, str],
    db_session: AsyncSession,
    test_clinic,
    test_patient,
):
    """The documented admin override used to 500.

    ``NoteService.update`` did not eager-load ``author``, and
    ``ClinicalNoteResponse`` declares the field, so building the response
    lazy-loaded the relationship inside an async session:

        1 validation error for ClinicalNoteResponse
        author
          Error extracting attribute: MissingGreenlet: greenlet_spawn has
          not been called; can't call await_only() here.

    Editing your *own* note never hit it — the author is the caller, so
    the relationship resolves from the identity map without IO. That is
    why this path had no test and shipped broken.
    """
    note_id, other_id = await _note_by_another_user(db_session, test_clinic.id, test_patient.id)

    resp = await client.patch(
        f"/api/v1/clinical_notes/notes/{note_id}",
        headers=auth_headers,
        json={"body": "Corrected by the admin"},
    )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["body"] == "Corrected by the admin"
    # The author must survive the edit, and stay the original author.
    assert data["author_id"] == other_id
    assert data["author"] is not None, "author relationship was not serialised"
    assert data["author"]["id"] == other_id


@pytest.mark.asyncio
async def test_author_can_still_edit_their_own_note(
    client: AsyncClient,
    auth_headers: dict[str, str],
    db_session: AsyncSession,
    test_clinic,
    test_patient,
):
    """The path that always worked, pinned so the eager load does not
    regress it."""
    created = await client.post(
        "/api/v1/clinical_notes/notes",
        headers=auth_headers,
        json={
            "note_type": "administrative",
            "owner_type": "patient",
            "owner_id": str(test_patient.id),
            "body": "Mine",
        },
    )
    assert created.status_code == 201, created.text
    note_id = created.json()["data"]["id"]

    resp = await client.patch(
        f"/api/v1/clinical_notes/notes/{note_id}",
        headers=auth_headers,
        json={"body": "Mine, edited"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["body"] == "Mine, edited"


# ---------------------------------------------------------------------------
# Attachments added while editing a note
# ---------------------------------------------------------------------------


async def _seed_document(db_session: AsyncSession, clinic_id, patient_id, title: str) -> str:
    """A patient document as the composer's uploader leaves it: not linked yet."""
    from app.core.auth.models import User
    from app.modules.media.models import Document

    user_id = (await db_session.execute(select(User))).scalars().first().id
    doc = Document(
        clinic_id=clinic_id,
        patient_id=patient_id,
        document_type="other",
        title=title,
        original_filename=f"{title}.pdf",
        storage_path=f"{clinic_id}/{patient_id}/{uuid4()}.pdf",
        mime_type="application/pdf",
        file_size=10,
        uploaded_by=user_id,
    )
    db_session.add(doc)
    await db_session.commit()
    return str(doc.id)


async def _diagnosis_note_with(client, auth_headers, patient_id: str, doc_id: str) -> str:
    resp = await client.post(
        "/api/v1/clinical_notes/notes",
        headers=auth_headers,
        json={
            "note_type": "diagnosis",
            "owner_type": "patient",
            "owner_id": patient_id,
            "body": "Caries 36",
            "attachment_document_ids": [doc_id],
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]["id"]


@pytest.mark.asyncio
async def test_edit_links_attachments_added_in_the_composer(
    client: AsyncClient,
    auth_headers: dict[str, str],
    db_session: AsyncSession,
    test_clinic,
    test_patient,
):
    """Every note surface shows the attach button while editing. The edit
    used to send only ``body``, so the uploaded file landed in the patient's
    documents and was never linked to the note, under a "saved" toast."""
    pid = str(test_patient.id)
    first = await _seed_document(db_session, test_clinic.id, test_patient.id, "xray-at-create")
    note_id = await _diagnosis_note_with(client, auth_headers, pid, first)
    added = await _seed_document(db_session, test_clinic.id, test_patient.id, "xray-at-edit")

    resp = await client.patch(
        f"/api/v1/clinical_notes/notes/{note_id}",
        headers=auth_headers,
        json={"body": "Caries 36, see x-ray", "attachment_document_ids": [added]},
    )
    assert resp.status_code == 200, resp.text
    attachments = resp.json()["data"]["attachments"]
    assert [a["document_id"] for a in attachments] == [first, added]
    # Appended after the existing attachment, not interleaved with it.
    assert [a["display_order"] for a in attachments] == [0, 1]

    feed = await client.get(f"/api/v1/clinical_notes/patients/{pid}/recent", headers=auth_headers)
    entry = next(e for e in feed.json()["data"] if e["id"] == note_id)
    assert [a["document_id"] for a in entry["attachments"]] == [first, added]

    # Linked to the note's owner too, as create does, so the owner's gallery sees it.
    owner = await client.get(
        f"/api/v1/media/attachments?owner_type=patient&owner_id={pid}", headers=auth_headers
    )
    assert added in [a["document_id"] for a in owner.json()["data"]]


@pytest.mark.asyncio
async def test_body_only_edit_keeps_existing_attachments(
    client: AsyncClient,
    auth_headers: dict[str, str],
    db_session: AsyncSession,
    test_clinic,
    test_patient,
):
    pid = str(test_patient.id)
    first = await _seed_document(db_session, test_clinic.id, test_patient.id, "xray")
    note_id = await _diagnosis_note_with(client, auth_headers, pid, first)

    resp = await client.patch(
        f"/api/v1/clinical_notes/notes/{note_id}",
        headers=auth_headers,
        json={"body": "Caries 36, reworded"},
    )
    assert resp.status_code == 200, resp.text
    assert [a["document_id"] for a in resp.json()["data"]["attachments"]] == [first]


@pytest.mark.asyncio
async def test_edit_refuses_another_patients_document(
    client: AsyncClient,
    auth_headers: dict[str, str],
    db_session: AsyncSession,
    test_clinic,
    test_patient,
):
    from app.modules.patients.models import Patient

    pid = str(test_patient.id)
    first = await _seed_document(db_session, test_clinic.id, test_patient.id, "xray")
    note_id = await _diagnosis_note_with(client, auth_headers, pid, first)

    other = Patient(id=uuid4(), clinic_id=test_clinic.id, first_name="Otro", last_name="Paciente")
    db_session.add(other)
    await db_session.commit()
    foreign = await _seed_document(db_session, test_clinic.id, other.id, "not-yours")

    resp = await client.patch(
        f"/api/v1/clinical_notes/notes/{note_id}",
        headers=auth_headers,
        json={"body": "Caries 36, edited", "attachment_document_ids": [foreign]},
    )
    assert resp.status_code == 400, resp.text

    # Nothing of the failed edit stuck: body and attachments are unchanged.
    feed = await client.get(f"/api/v1/clinical_notes/patients/{pid}/recent", headers=auth_headers)
    entry = next(e for e in feed.json()["data"] if e["id"] == note_id)
    assert entry["body"] == "Caries 36"
    assert [a["document_id"] for a in entry["attachments"]] == [first]
