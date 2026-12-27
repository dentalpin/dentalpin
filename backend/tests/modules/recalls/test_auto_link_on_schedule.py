"""``appointment.scheduled`` → auto-link a pending recall (issue #183).

``Recall.linked_appointment_id`` is an FK to ``appointments.id``. While this
handler opened its own session it wrote that FK from a second connection,
against an appointment the publisher had only flushed — invisible there, so
Postgres rejected the write, the bus swallowed the error and the auto-link
silently never happened. The handler is transactional now (ADR 0019).
"""

from __future__ import annotations

from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.modules.patients.models import Patient
from app.modules.recalls.models import Recall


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


async def _schedule(
    client: AsyncClient,
    headers: dict,
    patient_id: str,
    professional_id: str,
    recall_id: str | None = None,
    day: str = "2026-09-10",
):
    return await client.post(
        "/api/v1/agenda/appointments",
        headers=headers,
        json={
            "patient_id": patient_id,
            "recall_id": recall_id,
            "professional_id": professional_id,
            "cabinet": "Gabinete 1",
            "start_time": f"{day}T09:00:00Z",
            "end_time": f"{day}T09:30:00Z",
        },
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("log_first", [True, False])
@pytest.mark.parametrize("final_status", ["completed", "cancelled"])
async def test_scheduling_an_appointment_links_the_recall(
    log_first: bool,
    final_status: str,
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
    dentist_id: str,
) -> None:
    created = await client.post(
        "/api/v1/recalls/",
        headers=auth_headers,
        json={
            "patient_id": str(test_patient.id),
            "due_month": "2026-08-01",
            "reason": "hygiene",
            "priority": "normal",
        },
    )
    assert created.status_code == 201, created.text
    recall_id = created.json()["data"]["id"]

    async def log_attempt():
        response = await client.post(
            f"/api/v1/recalls/{recall_id}/attempts",
            headers=auth_headers,
            json={"channel": "phone", "outcome": "scheduled"},
        )
        assert response.status_code == 201

    if log_first:
        await log_attempt()
    res = await _schedule(client, auth_headers, str(test_patient.id), dentist_id)
    if not log_first:
        await log_attempt()
    assert res.status_code == 201, res.text
    appointment_id = res.json()["data"]["id"]

    recall = await db_session.get(Recall, recall_id)
    await db_session.refresh(recall)
    assert str(recall.linked_appointment_id) == appointment_id
    assert recall.status == "contacted_scheduled"

    transitions = (
        ["checked_in", "in_treatment", "completed"]
        if final_status == "completed"
        else ["cancelled"]
    )
    for status in transitions:
        response = await client.post(
            f"/api/v1/agenda/appointments/{appointment_id}/transitions",
            headers=auth_headers,
            json={"to_status": status},
        )
        assert response.status_code == 200, response.text
    await db_session.refresh(recall)
    if final_status == "completed":
        assert recall.status == "done"
        assert str(recall.linked_appointment_id) == appointment_id
    else:
        assert recall.status == "pending"
        assert recall.linked_appointment_id is None
        queue = await client.get(
            "/api/v1/recalls/", headers=auth_headers, params={"status": "to_call"}
        )
        assert [row["id"] for row in queue.json()["data"]] == [recall_id]


@pytest.mark.asyncio
async def test_ambiguous_recalls_are_left_alone(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
    dentist_id: str,
) -> None:
    """Two candidates → reception links manually; the handler must not guess."""
    for reason in ("hygiene", "checkup"):
        res = await client.post(
            "/api/v1/recalls/",
            headers=auth_headers,
            json={
                "patient_id": str(test_patient.id),
                "due_month": "2026-08-01",
                "reason": reason,
                "priority": "normal",
            },
        )
        assert res.status_code == 201, res.text
        if reason == "hygiene":
            selected_id = res.json()["data"]["id"]
            logged = await client.post(
                f"/api/v1/recalls/{selected_id}/attempts",
                headers=auth_headers,
                json={"channel": "phone", "outcome": "scheduled"},
            )
            assert logged.status_code == 201

    res = await _schedule(client, auth_headers, str(test_patient.id), dentist_id)
    assert res.status_code == 201, res.text

    linked = await db_session.scalars(
        select(Recall.linked_appointment_id).where(
            Recall.clinic_id == test_clinic.id, Recall.patient_id == test_patient.id
        )
    )
    assert set(linked.all()) == {None}

    # A deliberate selection disambiguates the next booking.
    response = await _schedule(
        client, auth_headers, str(test_patient.id), dentist_id, selected_id, day="2026-09-11"
    )
    assert response.status_code == 201, response.text
    selected = await db_session.get(Recall, selected_id)
    await db_session.refresh(selected)
    assert str(selected.linked_appointment_id) == response.json()["data"]["id"]
    linked = await db_session.scalars(
        select(Recall.linked_appointment_id).where(
            Recall.clinic_id == test_clinic.id,
            Recall.patient_id == test_patient.id,
            Recall.id != selected.id,
        )
    )
    assert linked.all() == [None]


@pytest.mark.asyncio
@pytest.mark.parametrize("foreign_clinic", [True, False])
async def test_explicit_recall_must_belong_to_the_clinic_and_patient(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
    dentist_id: str,
    foreign_clinic: bool,
) -> None:
    from datetime import date

    clinic = test_clinic
    if foreign_clinic:
        clinic = Clinic(name="Other clinic", tax_id="B99999999", settings={})
        db_session.add(clinic)
        await db_session.flush()
    other = Patient(clinic_id=clinic.id, first_name="Other", last_name="Patient")
    db_session.add(other)
    await db_session.flush()
    invalid = Recall(
        clinic_id=clinic.id, patient_id=other.id, due_month=date(2026, 8, 1), reason="checkup"
    )
    local = Recall(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        due_month=date(2026, 8, 1),
        reason="checkup",
    )
    db_session.add_all([invalid, local])
    await db_session.commit()
    response = await _schedule(
        client, auth_headers, str(test_patient.id), dentist_id, str(invalid.id)
    )
    assert response.status_code == 201, response.text
    for recall in (invalid, local):
        await db_session.refresh(recall)
        assert recall.linked_appointment_id is None
        assert recall.status == "pending"
