"""Patient and professional validation in the booking and payment services."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.core.agents.tools.registry import tool_registry
from app.core.auth.models import Clinic, ClinicMembership, User
from app.modules.agenda.models import Appointment
from app.modules.agenda.service import AppointmentService
from app.modules.patients.models import Patient
from app.modules.payments.models import Payment
from tests.test_module_tools import _ctx, _supervisor

START = datetime(2031, 3, 3, 10, 0, tzinfo=UTC)


async def _staff(db, clinic_id: UUID, role: str = "dentist") -> User:
    user = await _supervisor(db)
    db.add(ClinicMembership(id=uuid4(), user_id=user.id, clinic_id=clinic_id, role=role))
    await db.flush()
    return user


async def _patient(db, clinic_id: UUID, status: str = "active") -> Patient:
    patient = Patient(
        id=uuid4(), clinic_id=clinic_id, first_name="Pat", last_name="Ient", status=status
    )
    db.add(patient)
    await db.flush()
    return patient


@pytest.fixture
async def other_clinic(db_session) -> Clinic:
    clinic = Clinic(id=uuid4(), name="Other", tax_id="X99999999", settings={})
    db_session.add(clinic)
    await db_session.flush()
    return clinic


async def _tool_ctx(db, clinic_id: UUID):
    supervisor = await _staff(db, clinic_id, "admin")
    return await _ctx(
        db,
        clinic_id,
        ["agenda.appointments.write", "payments.record.write"],
        supervisor_id=supervisor.id,
    )


def _slot(patient_id: UUID, professional_id: UUID) -> dict:
    return {
        "patient_id": str(patient_id),
        "professional_id": str(professional_id),
        "start_time": START.isoformat(),
        "end_time": (START + timedelta(minutes=30)).isoformat(),
    }


async def _count(db, model) -> int:
    return await db.scalar(select(func.count()).select_from(model))


@pytest.mark.parametrize("case", ["other_clinic", "archived"])
async def test_booking_tool_refuses_a_patient_the_clinic_cannot_book(
    db_session, test_clinic, other_clinic, case
) -> None:
    dentist = await _staff(db_session, test_clinic.id)
    patient = (
        await _patient(db_session, other_clinic.id)
        if case == "other_clinic"
        else await _patient(db_session, test_clinic.id, status="archived")
    )
    ctx = await _tool_ctx(db_session, test_clinic.id)

    res = await tool_registry.call(ctx, "agenda.book_appointment", _slot(patient.id, dentist.id))

    assert res.ok, res.error
    assert res.data["error"] == "patient_not_found"
    assert await _count(db_session, Appointment) == 0


@pytest.mark.parametrize("case", ["other_clinic", "not_a_professional"])
async def test_booking_tool_refuses_someone_who_is_not_a_professional_here(
    db_session, test_clinic, other_clinic, test_patient, case
) -> None:
    person = (
        await _staff(db_session, other_clinic.id)
        if case == "other_clinic"
        else await _staff(db_session, test_clinic.id, "receptionist")
    )
    ctx = await _tool_ctx(db_session, test_clinic.id)

    res = await tool_registry.call(
        ctx, "agenda.book_appointment", _slot(test_patient.id, person.id)
    )

    assert res.ok, res.error
    assert res.data["error"] == "invalid_professional"
    assert await _count(db_session, Appointment) == 0


async def test_reschedule_tool_refuses_a_professional_of_another_clinic(
    db_session, test_clinic, other_clinic, test_patient
) -> None:
    dentist = await _staff(db_session, test_clinic.id)
    outsider = await _staff(db_session, other_clinic.id)
    ctx = await _tool_ctx(db_session, test_clinic.id)
    booked = await tool_registry.call(
        ctx, "agenda.book_appointment", _slot(test_patient.id, dentist.id)
    )
    assert booked.ok, booked.error

    res = await tool_registry.call(
        ctx,
        "agenda.reschedule_appointment",
        {
            "appointment_id": str(booked.data["id"]),
            "start_time": (START + timedelta(days=1)).isoformat(),
            "end_time": (START + timedelta(days=1, minutes=30)).isoformat(),
            "professional_id": str(outsider.id),
        },
    )

    assert res.ok, res.error
    assert res.data["error"] == "invalid_professional"
    row = await db_session.get(Appointment, UUID(str(booked.data["id"])), populate_existing=True)
    assert (row.professional_id, row.start_time) == (dentist.id, START)


async def test_update_refuses_a_patient_of_another_clinic(
    client, auth_headers, db_session, test_clinic, other_clinic, test_patient
) -> None:
    dentist = await _staff(db_session, test_clinic.id)
    outsider = await _patient(db_session, other_clinic.id)
    await db_session.commit()
    created = await client.post(
        "/api/v1/agenda/appointments",
        json=_slot(test_patient.id, dentist.id),
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text

    r = await client.put(
        f"/api/v1/agenda/appointments/{created.json()['data']['id']}",
        json={"patient_id": str(outsider.id)},
        headers=auth_headers,
    )
    assert r.status_code == 404, r.text


async def test_history_import_keeps_visits_of_archived_patients_and_former_staff(
    db_session, test_clinic
) -> None:
    former = await _staff(db_session, test_clinic.id, "assistant")
    archived = await _patient(db_session, test_clinic.id, status="archived")

    appt = await AppointmentService.create_appointment(
        db_session,
        test_clinic.id,
        {
            "patient_id": archived.id,
            "professional_id": former.id,
            "start_time": START,
            "end_time": START + timedelta(minutes=30),
        },
        historical_import=True,
    )
    assert appt.patient_id == archived.id


def _payment(patient_id: UUID) -> dict:
    return {
        "patient_id": str(patient_id),
        "amount": "50.00",
        "method": "cash",
        "payment_date": "2026-01-15",
        "allocations": [{"target_type": "on_account", "amount": "50.00"}],
    }


async def test_payment_route_refuses_a_patient_of_another_clinic(
    client, auth_headers, db_session, test_clinic, other_clinic
) -> None:
    outsider = await _patient(db_session, other_clinic.id)
    await db_session.commit()

    r = await client.post("/api/v1/payments", json=_payment(outsider.id), headers=auth_headers)

    assert r.status_code == 422, r.text
    assert "Patient not found" in r.text
    assert await _count(db_session, Payment) == 0


async def test_payment_tool_refuses_a_patient_of_another_clinic(
    db_session, test_clinic, other_clinic
) -> None:
    outsider = await _patient(db_session, other_clinic.id)
    ctx = await _tool_ctx(db_session, test_clinic.id)

    res = await tool_registry.call(ctx, "payments.record_payment", _payment(outsider.id))

    assert res.ok, res.error
    assert res.data == {"error": "workflow_error", "detail": "Patient not found"}
    assert await _count(db_session, Payment) == 0


async def test_an_archived_patient_can_still_settle_a_debt(
    client, auth_headers, db_session, test_clinic
) -> None:
    archived = await _patient(db_session, test_clinic.id, status="archived")
    await db_session.commit()

    r = await client.post("/api/v1/payments", json=_payment(archived.id), headers=auth_headers)

    assert r.status_code == 201, r.text
    assert Decimal(r.json()["data"]["amount"]) == Decimal("50.00")
