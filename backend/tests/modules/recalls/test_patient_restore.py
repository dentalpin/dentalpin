"""Restoring an archived patient brings their recalls back (#1573).

``patient.archived`` parks the patient's active recalls in ``needs_review``.
Nothing handled ``patient.restored``, so after a restore they stayed there:
off the call list and the counters, skipped by the auto-link and never
closed by the next visit. Now the recalls the archive parked get back the
status they had; one already in ``needs_review`` stays there.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.modules.patients.models import Patient
from app.modules.recalls.models import Recall

API = "/api/v1/agenda/appointments"


@pytest_asyncio.fixture
async def dentist_id(db_session: AsyncSession, test_clinic: Clinic) -> str:
    """Appointments require a dentist/hygienist of the clinic."""
    from app.core.auth.service import hash_password

    dentist = User(
        email=f"dentist-{uuid4().hex[:8]}@test.clinic",
        password_hash=hash_password("TestPass1234"),
        first_name="Ada",
        last_name="Lovelace",
    )
    db_session.add(dentist)
    await db_session.flush()
    db_session.add(ClinicMembership(user_id=dentist.id, clinic_id=test_clinic.id, role="dentist"))
    await db_session.flush()
    return str(dentist.id)


async def _create_recall(client: AsyncClient, headers: dict, patient_id: str, reason: str) -> str:
    res = await client.post(
        "/api/v1/recalls/",
        headers=headers,
        json={"patient_id": patient_id, "due_month": "2026-08-01", "reason": reason},
    )
    assert res.status_code == 201, res.text
    return res.json()["data"]["id"]


async def _book(client: AsyncClient, headers: dict, patient_id: str, dentist_id: str, day: str):
    res = await client.post(
        API,
        headers=headers,
        json={
            "patient_id": patient_id,
            "professional_id": dentist_id,
            "cabinet": "Gabinete 1",
            "start_time": f"{day}T09:00:00Z",
            "end_time": f"{day}T09:30:00Z",
        },
    )
    assert res.status_code == 201, res.text
    return res.json()["data"]["id"]


async def _to(client: AsyncClient, headers: dict, appointment_id: str, status: str) -> None:
    res = await client.post(
        f"{API}/{appointment_id}/transitions", headers=headers, json={"to_status": status}
    )
    assert res.status_code == 200, res.text


async def _complete(client: AsyncClient, headers: dict, appointment_id: str) -> None:
    for status in ("checked_in", "in_treatment", "completed"):
        await _to(client, headers, appointment_id, status)


async def _archive_and_restore(client: AsyncClient, headers: dict, patient_id: str) -> None:
    res = await client.delete(f"/api/v1/patients/{patient_id}", headers=headers)
    assert res.status_code == 204, res.text
    res = await client.post(f"/api/v1/patients/{patient_id}/restore", headers=headers)
    assert res.status_code == 200, res.text


async def _recall(db: AsyncSession, recall_id: str) -> tuple[str, str | None]:
    db.expire_all()
    recall = await db.get(Recall, recall_id)
    linked = str(recall.linked_appointment_id) if recall.linked_appointment_id else None
    return recall.status, linked


async def _on_call_list(client: AsyncClient, headers: dict, recall_id: str) -> bool:
    res = await client.get("/api/v1/recalls/?status=pending", headers=headers)
    assert res.status_code == 200, res.text
    return any(row["id"] == recall_id for row in res.json()["data"])


@pytest.mark.asyncio
async def test_restore_puts_a_pending_recall_back_on_the_call_list(
    client: AsyncClient,
    auth_headers: dict,
    test_patient: Patient,
    db_session: AsyncSession,
    dentist_id: str,
) -> None:
    patient_id = str(test_patient.id)
    recall_id = await _create_recall(client, auth_headers, patient_id, "hygiene")

    await _archive_and_restore(client, auth_headers, patient_id)

    assert await _recall(db_session, recall_id) == ("pending", None)
    assert await _on_call_list(client, auth_headers, recall_id)
    # Back in the active set: the next visit links it and closes it.
    visit = await _book(client, auth_headers, patient_id, dentist_id, "2026-09-10")
    assert await _recall(db_session, recall_id) == ("contacted_scheduled", visit)
    await _complete(client, auth_headers, visit)
    assert (await _recall(db_session, recall_id))[0] == "done"


@pytest.mark.asyncio
async def test_restore_keeps_a_booked_recall_linked_to_its_visit(
    client: AsyncClient,
    auth_headers: dict,
    test_patient: Patient,
    db_session: AsyncSession,
    dentist_id: str,
) -> None:
    patient_id = str(test_patient.id)
    recall_id = await _create_recall(client, auth_headers, patient_id, "hygiene")
    visit = await _book(client, auth_headers, patient_id, dentist_id, "2026-09-10")
    assert await _recall(db_session, recall_id) == ("contacted_scheduled", visit)

    await _archive_and_restore(client, auth_headers, patient_id)

    assert await _recall(db_session, recall_id) == ("contacted_scheduled", visit)
    await _complete(client, auth_headers, visit)
    assert (await _recall(db_session, recall_id))[0] == "done"


@pytest.mark.asyncio
async def test_visit_cancelled_while_archived_brings_the_recall_back_pending(
    client: AsyncClient,
    auth_headers: dict,
    test_patient: Patient,
    db_session: AsyncSession,
    dentist_id: str,
) -> None:
    patient_id = str(test_patient.id)
    recall_id = await _create_recall(client, auth_headers, patient_id, "hygiene")
    visit = await _book(client, auth_headers, patient_id, dentist_id, "2026-09-10")

    res = await client.delete(f"/api/v1/patients/{patient_id}", headers=auth_headers)
    assert res.status_code == 204, res.text
    await _to(client, auth_headers, visit, "cancelled")
    res = await client.post(f"/api/v1/patients/{patient_id}/restore", headers=auth_headers)
    assert res.status_code == 200, res.text

    assert await _recall(db_session, recall_id) == ("pending", None)


@pytest.mark.asyncio
async def test_visit_completed_while_archived_closes_the_recall(
    client: AsyncClient,
    auth_headers: dict,
    test_patient: Patient,
    db_session: AsyncSession,
    dentist_id: str,
) -> None:
    patient_id = str(test_patient.id)
    recall_id = await _create_recall(client, auth_headers, patient_id, "hygiene")
    visit = await _book(client, auth_headers, patient_id, dentist_id, "2026-09-10")

    res = await client.delete(f"/api/v1/patients/{patient_id}", headers=auth_headers)
    assert res.status_code == 204, res.text
    await _complete(client, auth_headers, visit)
    res = await client.post(f"/api/v1/patients/{patient_id}/restore", headers=auth_headers)
    assert res.status_code == 200, res.text

    assert (await _recall(db_session, recall_id))[0] == "done"


@pytest.mark.asyncio
async def test_restore_leaves_recalls_the_archive_did_not_park(
    client: AsyncClient,
    auth_headers: dict,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    patient_id = str(test_patient.id)
    # Already in ``needs_review`` before the archive (the leads routing does
    # this for a do-not-contact patient), and one closed while archived.
    reviewed_id = await _create_recall(client, auth_headers, patient_id, "checkup")
    reviewed = await db_session.get(Recall, reviewed_id)
    reviewed.status = "needs_review"
    await db_session.commit()
    closed_id = await _create_recall(client, auth_headers, patient_id, "hygiene")

    res = await client.delete(f"/api/v1/patients/{patient_id}", headers=auth_headers)
    assert res.status_code == 204, res.text
    res = await client.post(f"/api/v1/recalls/{closed_id}/cancel", headers=auth_headers, json={})
    assert res.status_code == 200, res.text
    res = await client.post(f"/api/v1/patients/{patient_id}/restore", headers=auth_headers)
    assert res.status_code == 200, res.text

    assert (await _recall(db_session, reviewed_id))[0] == "needs_review"
    assert (await _recall(db_session, closed_id))[0] == "cancelled"
    db_session.expire_all()
    for recall_id in (reviewed_id, closed_id):
        assert (await db_session.get(Recall, recall_id)).status_before_archive is None
