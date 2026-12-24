"""A patient created from an online booking keeps the language they booked in (#1764)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from booking_helpers import configure, dispatch, professional
from sqlalchemy import select

from app.modules.notifications.models import CommunicationMessage, NotificationPreference
from app.modules.online_booking.models import BookingRequest
from app.modules.patients.models import Patient


@pytest.fixture
def confirmations(monkeypatch):
    """Queue the appointment confirmation the way the installed module does."""
    from app.core.events import EventType, event_bus
    from app.modules.notifications.handlers import NotificationHandlers

    monkeypatch.setitem(
        event_bus._handlers,
        EventType.APPOINTMENT_SCHEDULED,
        [NotificationHandlers.on_appointment_scheduled],
    )


async def _spanish_clinic_request(db, clinic_id, language: str | None) -> tuple:
    from app.core.auth.models import Clinic

    clinic = await db.get(Clinic, clinic_id)
    clinic.settings = {**(clinic.settings or {}), "communication_language": "es"}
    staff = await professional(db, clinic_id)
    await configure(db, clinic_id, staff.id)
    start = datetime.now(UTC) + timedelta(days=2)
    item = BookingRequest(
        id=uuid4(),
        clinic_id=clinic_id,
        professional_id=staff.id,
        start_time=start,
        end_time=start + timedelta(minutes=30),
        status="confirmed",
        reason="checkup",
        confirmation_deadline=datetime.now(UTC),
        contact_name="Synthetic Visitor",
        contact_email="visitor-en@example.com",
        contact_phone="+34600123456",
        language=language,
    )
    db.add(item)
    await db.commit()
    return staff, item.id


async def _accept(client, auth_headers, clinic_id, item_id, staff, **body):
    response = await client.post(
        f"/api/v1/online_booking/requests/{item_id}/accept",
        headers={**auth_headers, "X-Clinic-ID": str(clinic_id)},
        json={"professional_id": str(staff.id), "duration_minutes": 30, **body},
    )
    assert response.status_code == 200, response.text


async def _confirmation(db) -> CommunicationMessage:
    db.expire_all()
    return await db.scalar(
        select(CommunicationMessage).where(
            CommunicationMessage.template_key == "appointment_confirmation"
        )
    )


@pytest.mark.asyncio
async def test_new_patient_gets_the_appointment_confirmation_in_the_booking_language(
    client, db_session, auth_headers, test_clinic, delivery, confirmations
):
    staff, item_id = await _spanish_clinic_request(db_session, test_clinic.id, "en")
    await _accept(
        client, auth_headers, test_clinic.id, item_id, staff, first_name="Synthetic", last_name="V"
    )
    await dispatch(db_session)
    message = await _confirmation(db_session)
    assert message.context_data["locale"] == "en"
    assert message.status == "sent"
    assert not delivery[-1].subject.startswith("Confirmación")
    row = await db_session.scalar(select(BookingRequest).where(BookingRequest.id == item_id))
    prefs = await db_session.scalar(
        select(NotificationPreference).where(NotificationPreference.patient_id == row.patient_id)
    )
    assert prefs.preferred_locale == "en"
    patient = await db_session.scalar(select(Patient).where(Patient.id == row.patient_id))
    assert patient.preferred_language == "en"


@pytest.mark.asyncio
async def test_request_without_language_keeps_the_clinic_language(
    client, db_session, auth_headers, test_clinic, delivery, confirmations
):
    staff, item_id = await _spanish_clinic_request(db_session, test_clinic.id, None)
    await _accept(
        client, auth_headers, test_clinic.id, item_id, staff, first_name="Synthetic", last_name="V"
    )
    message = await _confirmation(db_session)
    assert message.context_data["locale"] == "es"
    row = await db_session.scalar(select(BookingRequest).where(BookingRequest.id == item_id))
    prefs = await db_session.scalar(
        select(NotificationPreference).where(NotificationPreference.patient_id == row.patient_id)
    )
    assert prefs is None


@pytest.mark.asyncio
async def test_existing_patient_keeps_their_own_language(
    client, db_session, auth_headers, test_clinic, delivery, confirmations
):
    """Booking in English never rewrites an existing patient's preference."""
    staff, item_id = await _spanish_clinic_request(db_session, test_clinic.id, "en")
    patient = Patient(
        clinic_id=test_clinic.id, first_name="Known", last_name="Patient", email="k@example.com"
    )
    db_session.add(patient)
    await db_session.flush()
    patient_id = patient.id
    db_session.add(
        NotificationPreference(
            clinic_id=test_clinic.id, patient_id=patient_id, preferred_locale="es"
        )
    )
    await db_session.commit()
    await _accept(client, auth_headers, test_clinic.id, item_id, staff, patient_id=str(patient_id))
    message = await _confirmation(db_session)
    assert message.context_data["locale"] == "es"
    prefs = await db_session.scalar(
        select(NotificationPreference).where(NotificationPreference.patient_id == patient_id)
    )
    assert prefs.preferred_locale == "es"
    patient = await db_session.scalar(select(Patient).where(Patient.id == patient_id))
    assert patient.preferred_language == "es"
