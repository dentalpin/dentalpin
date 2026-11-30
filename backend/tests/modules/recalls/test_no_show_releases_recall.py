"""``appointment.no_show`` frees the linked recall (#1308).

Recalls only listened to ``appointment.cancelled``. A missed visit left the
recall ``contacted_scheduled`` and linked to the no-show for ever: off the
call list, skipped by auto-link (it already had a link) and never closed,
because completion only closes the recall linked to the completed visit.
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


async def _recall(db: AsyncSession, recall_id: str) -> tuple[str, str | None]:
    db.expire_all()
    recall = await db.get(Recall, recall_id)
    linked = str(recall.linked_appointment_id) if recall.linked_appointment_id else None
    return recall.status, linked


@pytest.mark.asyncio
async def test_no_show_sends_the_recall_back_and_the_next_visit_closes_it(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
    dentist_id: str,
) -> None:
    patient_id = str(test_patient.id)
    created = await client.post(
        "/api/v1/recalls/",
        headers=auth_headers,
        json={
            "patient_id": patient_id,
            "due_month": "2026-08-01",
            "reason": "hygiene",
            "priority": "normal",
        },
    )
    assert created.status_code == 201, created.text
    recall_id = created.json()["data"]["id"]

    missed = await _book(client, auth_headers, patient_id, dentist_id, "2026-09-10")
    assert await _recall(db_session, recall_id) == ("contacted_scheduled", missed)

    await _to(client, auth_headers, missed, "no_show")
    assert await _recall(db_session, recall_id) == ("pending", None)

    # Freed, the recall links to the next visit and closes with it.
    nxt = await _book(client, auth_headers, patient_id, dentist_id, "2026-09-20")
    assert await _recall(db_session, recall_id) == ("contacted_scheduled", nxt)
    for status in ("checked_in", "in_treatment", "completed"):
        await _to(client, auth_headers, nxt, status)
    assert (await _recall(db_session, recall_id))[0] == "done"
