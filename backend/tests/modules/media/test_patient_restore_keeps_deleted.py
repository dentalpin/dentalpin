"""``patient.restored`` brings back only the documents the archive cascade
archived (#1471).

A document staff deleted (``DELETE /documents/{id}``, a soft-archive) before
the patient was archived used to come back after an archive + restore cycle,
because the restore cascade re-activated every archived document of the
patient.
"""

from __future__ import annotations

from io import BytesIO

import pytest
from httpx import AsyncClient
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.media.models import Document
from app.modules.patients.models import Patient

_PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"


async def _upload(client: AsyncClient, headers: dict, patient_id: str, title: str) -> str:
    response = await client.post(
        f"/api/v1/media/patients/{patient_id}/documents",
        headers=headers,
        files={"file": (f"{title}.pdf", BytesIO(_PDF), "application/pdf")},
        data={"document_type": "other", "title": title},
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def _listed_titles(client: AsyncClient, headers: dict, patient_id: str) -> set[str]:
    response = await client.get(f"/api/v1/media/patients/{patient_id}/documents", headers=headers)
    assert response.status_code == 200, response.text
    return {d["title"] for d in response.json()["data"]}


@pytest.mark.asyncio
async def test_restore_does_not_bring_back_documents_deleted_before_archive(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
) -> None:
    pid = str(test_patient.id)
    await _upload(client, auth_headers, pid, "kept")
    deleted_id = await _upload(client, auth_headers, pid, "deleted")

    response = await client.delete(f"/api/v1/media/documents/{deleted_id}", headers=auth_headers)
    assert response.status_code == 204, response.text
    assert await _listed_titles(client, auth_headers, pid) == {"kept"}

    response = await client.delete(f"/api/v1/patients/{pid}", headers=auth_headers)
    assert response.status_code == 204, response.text
    assert await _listed_titles(client, auth_headers, pid) == set()

    response = await client.post(f"/api/v1/patients/{pid}/restore", headers=auth_headers)
    assert response.status_code == 200, response.text

    assert await _listed_titles(client, auth_headers, pid) == {"kept"}


@pytest.mark.asyncio
async def test_second_archive_cycle_still_keeps_deleted_documents_out(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
) -> None:
    pid = str(test_patient.id)
    await _upload(client, auth_headers, pid, "kept")
    deleted_id = await _upload(client, auth_headers, pid, "deleted")

    for _ in range(2):
        await client.delete(f"/api/v1/patients/{pid}", headers=auth_headers)
        await client.post(f"/api/v1/patients/{pid}/restore", headers=auth_headers)
        assert await _listed_titles(client, auth_headers, pid) == {"kept", "deleted"}

    # Deleted while the patient is archived: still stays deleted on restore.
    await client.delete(f"/api/v1/patients/{pid}", headers=auth_headers)
    response = await client.delete(f"/api/v1/media/documents/{deleted_id}", headers=auth_headers)
    assert response.status_code == 204, response.text
    await client.post(f"/api/v1/patients/{pid}/restore", headers=auth_headers)
    assert await _listed_titles(client, auth_headers, pid) == {"kept"}


@pytest.mark.asyncio
async def test_med_0003_backfill_keeps_legacy_rows_sensible(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    """Rows archived before the flag existed: an archived patient's documents
    still come back on restore; an active patient's deleted ones never do."""
    from app.modules.media.migrations.versions.med_0003_backfill_archived_with_patient import (
        BACKFILL_SQL,
    )

    active_pid = str(test_patient.id)
    await _upload(client, auth_headers, active_pid, "active-kept")
    await _upload(client, auth_headers, active_pid, "active-deleted")

    archived = Patient(clinic_id=test_clinic.id, first_name="Archivada", last_name="Legacy")
    db_session.add(archived)
    await db_session.commit()
    archived_pid = str(archived.id)
    await _upload(client, auth_headers, archived_pid, "archived-doc")

    # The state the old code left behind: archived rows without the flag.
    await db_session.execute(
        update(Document)
        .where(Document.title.in_(["active-deleted", "archived-doc"]))
        .values(status="archived", extra_data={})
    )
    await db_session.execute(
        update(Patient).where(Patient.id == archived.id).values(status="archived")
    )
    await db_session.execute(text(BACKFILL_SQL))
    await db_session.commit()

    response = await client.post(f"/api/v1/patients/{archived_pid}/restore", headers=auth_headers)
    assert response.status_code == 200, response.text
    assert await _listed_titles(client, auth_headers, archived_pid) == {"archived-doc"}

    await client.delete(f"/api/v1/patients/{active_pid}", headers=auth_headers)
    await client.post(f"/api/v1/patients/{active_pid}/restore", headers=auth_headers)
    assert await _listed_titles(client, auth_headers, active_pid) == {"active-kept"}
