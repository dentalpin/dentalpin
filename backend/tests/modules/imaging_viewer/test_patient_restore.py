"""``patient.restored`` brings back the studies and annotations the
``patient.archived`` cascade archived, and only those (#1528).

Before the fix imaging_viewer did not consume ``patient.restored``: after an
archive + restore cycle media put the X-ray files back, but the study list
stayed empty, and re-indexing created a new study while the annotations
stayed on the old archived one. Rows staff archived by hand stay archived,
as #1471 does for documents.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.imaging_viewer.models import ImagingAnnotation, ImagingStudy
from app.modules.imaging_viewer.service import AnnotationService
from app.modules.media.models import Document
from app.modules.patients.models import Patient
from tests.modules.imaging_viewer.test_annotations import (  # noqa: F401 — fixture
    _FakeStorage,
    _study,
    _user_id,
    fake_storage,
)


async def _note(db: AsyncSession, clinic: Clinic, study: ImagingStudy, body: str):
    return await AnnotationService.create(
        db, clinic.id, study.id, await _user_id(db), "note", {"points": [[0, 0]], "text": body}
    )


async def _status(db: AsyncSession, model, row_id) -> str:
    db.expire_all()
    return (await db.execute(select(model.status).where(model.id == row_id))).scalar_one()


async def _listed(client: AsyncClient, headers: dict, patient_id) -> set[str]:
    response = await client.get(
        f"/api/v1/imaging_viewer/patients/{patient_id}/studies", headers=headers
    )
    assert response.status_code == 200, response.text
    return {s["id"] for s in response.json()["data"]}


async def _archive_and_restore(client: AsyncClient, headers: dict, patient_id) -> None:
    response = await client.delete(f"/api/v1/patients/{patient_id}", headers=headers)
    assert response.status_code == 204, response.text
    response = await client.post(f"/api/v1/patients/{patient_id}/restore", headers=headers)
    assert response.status_code == 200, response.text


@pytest.mark.asyncio
async def test_restore_brings_back_studies_and_annotations(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
    fake_storage: _FakeStorage,  # noqa: F811
) -> None:
    study = await _study(db_session, test_clinic, test_patient, fake_storage)
    note = await _note(db_session, test_clinic, study, "caries 36")
    study_id, note_id = study.id, note.id

    response = await client.delete(f"/api/v1/patients/{test_patient.id}", headers=auth_headers)
    assert response.status_code == 204, response.text
    assert await _listed(client, auth_headers, test_patient.id) == set()

    response = await client.post(
        f"/api/v1/patients/{test_patient.id}/restore", headers=auth_headers
    )
    assert response.status_code == 200, response.text

    assert await _listed(client, auth_headers, test_patient.id) == {str(study_id)}
    assert await _status(db_session, ImagingAnnotation, note_id) == "active"
    response = await client.get(
        f"/api/v1/imaging_viewer/studies/{study_id}/annotations", headers=auth_headers
    )
    assert response.status_code == 200, response.text
    assert [a["id"] for a in response.json()["data"]] == [str(note_id)]


@pytest.mark.asyncio
async def test_restore_keeps_rows_archived_by_hand_archived(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
    fake_storage: _FakeStorage,  # noqa: F811
) -> None:
    kept = await _study(db_session, test_clinic, test_patient, fake_storage)
    removed = await _study(db_session, test_clinic, test_patient, fake_storage)
    kept_note = await _note(db_session, test_clinic, kept, "kept")
    removed_note = await _note(db_session, test_clinic, kept, "removed")
    kept_id, removed_id = kept.id, removed.id
    kept_note_id, removed_note_id = kept_note.id, removed_note.id
    pid = test_patient.id  # _status() expires the session

    response = await client.delete(
        f"/api/v1/imaging_viewer/studies/{removed_id}", headers=auth_headers
    )
    assert response.status_code == 204, response.text
    response = await client.delete(
        f"/api/v1/imaging_viewer/annotations/{removed_note_id}", headers=auth_headers
    )
    assert response.status_code == 204, response.text

    for _ in range(2):  # a second cycle must not resurrect them either
        await _archive_and_restore(client, auth_headers, pid)
        assert await _listed(client, auth_headers, pid) == {str(kept_id)}
        assert await _status(db_session, ImagingStudy, removed_id) == "archived"
        assert await _status(db_session, ImagingAnnotation, kept_note_id) == "active"
        assert await _status(db_session, ImagingAnnotation, removed_note_id) == "archived"


@pytest.mark.asyncio
async def test_hand_delete_while_patient_archived_is_final(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
    fake_storage: _FakeStorage,  # noqa: F811
) -> None:
    """Archiving a study, or deleting its file, while the patient is archived
    is a hand delete: the restore must not bring that study back (a study
    whose file stays deleted would list and then fail to render, #1432)."""
    by_study = await _study(db_session, test_clinic, test_patient, fake_storage)
    by_document = await _study(db_session, test_clinic, test_patient, fake_storage)
    note = await _note(db_session, test_clinic, by_study, "on the archived study")
    by_study_id, by_document_id, note_id = by_study.id, by_document.id, note.id
    document_id = by_document.document_id

    response = await client.delete(f"/api/v1/patients/{test_patient.id}", headers=auth_headers)
    assert response.status_code == 204, response.text

    response = await client.delete(
        f"/api/v1/imaging_viewer/studies/{by_study_id}", headers=auth_headers
    )
    assert response.status_code == 204, response.text
    response = await client.delete(f"/api/v1/media/documents/{document_id}", headers=auth_headers)
    assert response.status_code == 204, response.text

    response = await client.post(
        f"/api/v1/patients/{test_patient.id}/restore", headers=auth_headers
    )
    assert response.status_code == 200, response.text

    assert await _listed(client, auth_headers, test_patient.id) == set()
    assert await _status(db_session, ImagingStudy, by_study_id) == "archived"
    assert await _status(db_session, ImagingStudy, by_document_id) == "archived"
    assert await _status(db_session, ImagingAnnotation, note_id) == "archived"


@pytest.mark.asyncio
async def test_iv_0002_backfill_marks_only_cascade_shaped_rows(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
    fake_storage: _FakeStorage,  # noqa: F811
) -> None:
    """Rows archived before the marker existed: an archived patient's studies
    come back on restore, unless their file was deleted by hand; an active
    patient's archived studies never do."""
    from app.modules.imaging_viewer.migrations.versions.iv_0002_archived_with_patient import (
        BACKFILL_ANNOTATIONS_SQL,
        BACKFILL_STUDIES_SQL,
    )

    active_study = await _study(db_session, test_clinic, test_patient, fake_storage)
    archived = Patient(clinic_id=test_clinic.id, first_name="Archivada", last_name="Legacy")
    db_session.add(archived)
    await db_session.commit()
    back = await _study(db_session, test_clinic, archived, fake_storage)
    file_gone = await _study(db_session, test_clinic, archived, fake_storage)
    note = await _note(db_session, test_clinic, back, "legacy")
    ids = {
        "active": active_study.id,
        "back": back.id,
        "file_gone": file_gone.id,
        "note": note.id,
    }
    pid, archived_pid = test_patient.id, archived.id
    file_gone_doc = file_gone.document_id

    # The state the old code left behind: archived rows without a marker,
    # documents of the archived patient flagged by med_0003 except the one
    # deleted by hand.
    await db_session.execute(
        update(ImagingStudy)
        .where(ImagingStudy.id.in_([ids["active"], ids["back"], ids["file_gone"]]))
        .values(status="archived", archived_with_patient=False)
    )
    await db_session.execute(
        update(ImagingAnnotation)
        .where(ImagingAnnotation.id == ids["note"])
        .values(status="archived", archived_with_patient=False)
    )
    await db_session.execute(
        update(Document)
        .where(Document.patient_id == archived_pid)
        .values(status="archived", extra_data={"archived_with_patient": True})
    )
    await db_session.execute(
        update(Document).where(Document.id == file_gone_doc).values(extra_data={})
    )
    await db_session.execute(
        update(Patient).where(Patient.id == archived_pid).values(status="archived")
    )
    await db_session.execute(text(BACKFILL_STUDIES_SQL))
    await db_session.execute(text(BACKFILL_ANNOTATIONS_SQL))
    await db_session.commit()

    response = await client.post(f"/api/v1/patients/{archived_pid}/restore", headers=auth_headers)
    assert response.status_code == 200, response.text
    assert await _listed(client, auth_headers, archived_pid) == {str(ids["back"])}
    assert await _status(db_session, ImagingAnnotation, ids["note"]) == "active"
    assert await _status(db_session, ImagingStudy, ids["file_gone"]) == "archived"

    await _archive_and_restore(client, auth_headers, pid)
    assert await _listed(client, auth_headers, pid) == set()
