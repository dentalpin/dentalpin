"""Accepting a request at another time agreed with the patient (#1614)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from booking_helpers import appointment, configure, professional, tomorrow_at
from sqlalchemy import select

from app.core.auth.models import Clinic
from app.modules.agenda.models import Appointment
from app.modules.online_booking.models import BookingRequest


async def _confirmed(db, clinic_id, professional_id, start) -> BookingRequest:
    item = BookingRequest(
        id=uuid4(),
        clinic_id=clinic_id,
        professional_id=professional_id,
        start_time=start,
        end_time=start + timedelta(minutes=30),
        status="confirmed",
        reason="checkup",
        confirmation_deadline=datetime.now(UTC),
        contact_name="Cher Synthetic",
        contact_email="resched@example.com",
        contact_phone="+34 600 000 000",
    )
    db.add(item)
    await db.commit()
    return item


def _body(staff, **extra) -> dict:
    return {
        "first_name": "Synthetic",
        "last_name": "Patient",
        "professional_id": str(staff.id),
        "duration_minutes": 30,
        **extra,
    }


@pytest.mark.asyncio
async def test_accept_at_another_time_books_there_and_frees_the_original(
    client, db_session, auth_headers, test_clinic
):
    staff = await professional(db_session, test_clinic.id)
    await configure(db_session, test_clinic.id, staff.id)
    requested = tomorrow_at(9)
    agreed = tomorrow_at(15)
    item = await _confirmed(db_session, test_clinic.id, staff.id, requested)
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}

    response = await client.post(
        f"/api/v1/online_booking/requests/{item.id}/accept",
        headers=headers,
        json=_body(staff, start_time=agreed.isoformat()),
    )
    assert response.status_code == 200, response.text
    await db_session.refresh(item)
    appt = await db_session.get(Appointment, item.appointment_id)
    assert appt.start_time == agreed
    assert appt.end_time == agreed + timedelta(minutes=30)
    # The request keeps the slot that was asked for.
    assert item.status == "accepted" and item.start_time == requested

    # The handled history shows and links the booked time, not the asked one.
    history = await client.get("/api/v1/online_booking/requests?status=accepted", headers=headers)
    assert history.status_code == 200, history.text
    row = next(r for r in history.json()["data"] if r["id"] == str(item.id))
    assert datetime.fromisoformat(row["appointment_start_time"]) == agreed

    # The original slot is free again, the new one is not.
    other = await _confirmed(db_session, test_clinic.id, staff.id, requested)
    result = await client.post(
        f"/api/v1/online_booking/requests/{other.id}/accept",
        headers=headers,
        json=_body(staff),
    )
    assert result.status_code == 200, result.text
    clash = await _confirmed(db_session, test_clinic.id, staff.id, tomorrow_at(20))
    result = await client.post(
        f"/api/v1/online_booking/requests/{clash.id}/accept",
        headers=headers,
        json=_body(staff, start_time=agreed.isoformat()),
    )
    assert result.status_code == 409, result.text


@pytest.mark.asyncio
async def test_accept_at_an_occupied_time_conflicts_and_changes_nothing(
    client, db_session, auth_headers, test_clinic
):
    staff = await professional(db_session, test_clinic.id)
    await configure(db_session, test_clinic.id, staff.id)
    item = await _confirmed(db_session, test_clinic.id, staff.id, tomorrow_at(9))
    db_session.add(appointment(test_clinic.id, staff.id, tomorrow_at(11)))
    await db_session.commit()

    response = await client.post(
        f"/api/v1/online_booking/requests/{item.id}/accept",
        headers={**auth_headers, "X-Clinic-ID": str(test_clinic.id)},
        json=_body(staff, start_time=tomorrow_at(11, 15).isoformat()),
    )
    assert response.status_code == 409, response.text
    await db_session.refresh(item)
    assert item.status == "confirmed" and item.appointment_id is None


@pytest.mark.asyncio
@pytest.mark.parametrize("offset", [timedelta(minutes=-5), timedelta(days=-1)])
async def test_accept_in_the_past_is_rejected(
    client, db_session, auth_headers, test_clinic, offset
):
    staff = await professional(db_session, test_clinic.id)
    await configure(db_session, test_clinic.id, staff.id)
    item = await _confirmed(db_session, test_clinic.id, staff.id, tomorrow_at(9))
    response = await client.post(
        f"/api/v1/online_booking/requests/{item.id}/accept",
        headers={**auth_headers, "X-Clinic-ID": str(test_clinic.id)},
        json=_body(staff, start_time=(datetime.now(UTC) + offset).isoformat()),
    )
    assert response.status_code == 422, response.text
    await db_session.refresh(item)
    assert item.status == "confirmed"


@pytest.mark.asyncio
async def test_accept_rejects_a_naive_start_time(client, db_session, auth_headers, test_clinic):
    staff = await professional(db_session, test_clinic.id)
    item = await _confirmed(db_session, test_clinic.id, staff.id, tomorrow_at(9))
    response = await client.post(
        f"/api/v1/online_booking/requests/{item.id}/accept",
        headers={**auth_headers, "X-Clinic-ID": str(test_clinic.id)},
        json=_body(staff, start_time="2099-01-01T10:00:00"),
    )
    assert response.status_code == 422, response.text


@pytest.mark.asyncio
async def test_accept_without_start_time_uses_the_requested_slot(
    client, db_session, auth_headers, test_clinic
):
    staff = await professional(db_session, test_clinic.id)
    requested = tomorrow_at(9)
    item = await _confirmed(db_session, test_clinic.id, staff.id, requested)
    response = await client.post(
        f"/api/v1/online_booking/requests/{item.id}/accept",
        headers={**auth_headers, "X-Clinic-ID": str(test_clinic.id)},
        json=_body(staff),
    )
    assert response.status_code == 200, response.text
    await db_session.refresh(item)
    assert (await db_session.get(Appointment, item.appointment_id)).start_time == requested


@pytest.mark.asyncio
async def test_acceptance_email_carries_the_final_time(
    client, db_session, auth_headers, test_clinic, monkeypatch
):
    from app.core.events import EventType, event_bus
    from app.modules.notifications.handlers import NotificationHandlers
    from app.modules.notifications.models import ClinicNotificationSettings, CommunicationMessage

    monkeypatch.setitem(
        event_bus._handlers,
        EventType.APPOINTMENT_SCHEDULED,
        [NotificationHandlers.on_appointment_scheduled],
    )
    db_session.add(
        ClinicNotificationSettings(
            clinic_id=test_clinic.id,
            settings={"appointment_confirmation": {"enabled": True, "auto_send": True}},
        )
    )
    staff = await professional(db_session, test_clinic.id)
    item = await _confirmed(db_session, test_clinic.id, staff.id, tomorrow_at(9))
    agreed = tomorrow_at(16, 30)
    response = await client.post(
        f"/api/v1/online_booking/requests/{item.id}/accept",
        headers={**auth_headers, "X-Clinic-ID": str(test_clinic.id)},
        json=_body(staff, start_time=agreed.isoformat()),
    )
    assert response.status_code == 200, response.text
    await db_session.refresh(item)
    messages = (
        (
            await db_session.execute(
                select(CommunicationMessage).where(
                    CommunicationMessage.patient_id == item.patient_id,
                    CommunicationMessage.template_key == "appointment_confirmation",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(messages) == 1
    context = messages[0].context_data or {}
    assert context["appointment_start_at"] == agreed.isoformat()
    local = agreed.astimezone(ZoneInfo(test_clinic.timezone or "UTC"))
    assert context["appointment_time"] == local.strftime("%H:%M")


@pytest.mark.asyncio
async def test_accept_is_isolated_per_clinic(client, db_session, auth_headers, test_clinic):
    other = Clinic(id=uuid4(), name="Synthetic other", tax_id="B00000000", address={}, settings={})
    db_session.add(other)
    await db_session.flush()
    foreign_staff = await professional(db_session, other.id)
    foreign = await _confirmed(db_session, other.id, foreign_staff.id, tomorrow_at(9))
    staff = await professional(db_session, test_clinic.id)
    response = await client.post(
        f"/api/v1/online_booking/requests/{foreign.id}/accept",
        headers={**auth_headers, "X-Clinic-ID": str(test_clinic.id)},
        json=_body(staff, start_time=tomorrow_at(15).isoformat()),
    )
    assert response.status_code == 404, response.text
    await db_session.refresh(foreign)
    assert foreign.status == "confirmed" and foreign.appointment_id is None
    assert (
        await db_session.scalar(select(Appointment.id).where(Appointment.clinic_id == other.id))
    ) is None
