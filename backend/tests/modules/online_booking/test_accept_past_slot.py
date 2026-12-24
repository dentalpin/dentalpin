"""Accepting or rejecting a confirmed request whose requested slot has passed (#1630)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from booking_helpers import appointment, configure, professional, tomorrow_at
from sqlalchemy import select

from app.modules.agenda.models import Appointment
from app.modules.online_booking.exceptions import BookingConflictError
from app.modules.online_booking.models import BookingRequest
from app.modules.online_booking.service import CONFIRMED_GRACE, PATIENT_LIMIT_REACHED, reserve
from app.modules.online_booking.tasks import cleanup

URL = "/api/v1/online_booking/requests"


async def _confirmed(db, clinic_id, professional_id, start) -> BookingRequest:
    item = BookingRequest(
        id=uuid4(),
        clinic_id=clinic_id,
        professional_id=professional_id,
        start_time=start,
        end_time=start + timedelta(minutes=30),
        status="confirmed",
        reason="checkup",
        confirmation_deadline=start - timedelta(hours=1),
        contact_name="Synthetic Caller",
        contact_email="pastslot@example.invalid",
        contact_phone="+34 600 000 001",
    )
    db.add(item)
    await db.commit()
    return item


def _body(staff, **extra) -> dict:
    return {
        "first_name": "Synthetic",
        "last_name": "Caller",
        "professional_id": str(staff.id),
        "duration_minutes": 30,
        **extra,
    }


@pytest.mark.asyncio
async def test_past_slot_confirmed_is_pending_within_grace_and_expired_after(
    client, db_session, auth_headers, test_clinic
):
    staff = await professional(db_session, test_clinic.id)
    now = datetime.now(UTC)
    within = await _confirmed(db_session, test_clinic.id, staff.id, now - timedelta(hours=3))
    lapsed = await _confirmed(
        db_session, test_clinic.id, staff.id, now - CONFIRMED_GRACE - timedelta(minutes=5)
    )
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}

    pending = await client.get(URL, headers=headers)
    assert pending.status_code == 200, pending.text
    assert [row["id"] for row in pending.json()["data"]] == [str(within.id)]

    count = await client.get(f"{URL}/count", headers=headers)
    assert count.status_code == 200 and count.json()["data"] == 1

    expired = await client.get(f"{URL}?status=expired", headers=headers)
    assert expired.status_code == 200, expired.text
    rows = expired.json()["data"]
    assert [row["id"] for row in rows] == [str(lapsed.id)]
    assert datetime.fromisoformat(rows[0]["decided_at"]) == lapsed.start_time + CONFIRMED_GRACE

    # Past the grace window: neither accept (even with a future time) nor reject succeeds.
    for path, payload in (
        (f"{URL}/{lapsed.id}/accept", _body(staff, start_time=tomorrow_at(11).isoformat())),
        (f"{URL}/{lapsed.id}/reject", {"message": "Synthetic too late"}),
    ):
        response = await client.post(path, headers=headers, json=payload)
        assert response.status_code == 409, response.text


@pytest.mark.asyncio
async def test_past_slot_accept_requires_future_start_time(
    client, db_session, auth_headers, test_clinic
):
    staff = await professional(db_session, test_clinic.id)
    await configure(db_session, test_clinic.id, staff.id)
    now = datetime.now(UTC)
    item = await _confirmed(db_session, test_clinic.id, staff.id, now - timedelta(hours=2))
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}

    missing = await client.post(f"{URL}/{item.id}/accept", headers=headers, json=_body(staff))
    assert missing.status_code == 422, missing.text
    assert "future" in missing.text.lower() or "passed" in missing.text.lower()

    still_past = await client.post(
        f"{URL}/{item.id}/accept",
        headers=headers,
        json=_body(staff, start_time=(now - timedelta(minutes=10)).isoformat()),
    )
    assert still_past.status_code == 422, still_past.text

    await db_session.refresh(item)
    assert item.status == "confirmed" and item.appointment_id is None


@pytest.mark.asyncio
async def test_past_slot_accept_with_future_time_books_new_slot_and_keeps_requested(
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
    await configure(db_session, test_clinic.id, staff.id)
    requested = datetime.now(UTC) - timedelta(hours=4)
    occupied_slot = tomorrow_at(10)
    agreed = tomorrow_at(14, 30)
    db_session.add(appointment(test_clinic.id, staff.id, occupied_slot))
    item = await _confirmed(db_session, test_clinic.id, staff.id, requested)
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}

    # Overlap check still protects the chosen future slot.
    clash = await client.post(
        f"{URL}/{item.id}/accept",
        headers=headers,
        json=_body(staff, start_time=occupied_slot.isoformat()),
    )
    assert clash.status_code == 409, clash.text

    accepted = await client.post(
        f"{URL}/{item.id}/accept",
        headers=headers,
        json=_body(staff, start_time=agreed.isoformat()),
    )
    assert accepted.status_code == 200, accepted.text
    await db_session.refresh(item)
    assert item.status == "accepted"
    assert item.start_time == requested
    appt = await db_session.get(Appointment, item.appointment_id)
    assert appt is not None and appt.start_time == agreed
    assert appt.end_time == agreed + timedelta(minutes=30)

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
async def test_past_slot_reject_works_within_grace_window(
    client, db_session, auth_headers, test_clinic
):
    staff = await professional(db_session, test_clinic.id)
    item = await _confirmed(
        db_session, test_clinic.id, staff.id, datetime.now(UTC) - timedelta(days=2)
    )
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}

    response = await client.post(
        f"{URL}/{item.id}/reject",
        headers=headers,
        json={"message": "Synthetic please pick another day"},
    )
    assert response.status_code == 200, response.text
    await db_session.refresh(item)
    assert item.status == "rejected"


@pytest.mark.asyncio
async def test_cleanup_expires_confirmed_only_after_grace_window(db_session, test_clinic):
    staff = await professional(db_session, test_clinic.id)
    now = datetime.now(UTC)
    within = await _confirmed(db_session, test_clinic.id, staff.id, now - timedelta(days=2))
    lapsed = await _confirmed(
        db_session, test_clinic.id, staff.id, now - CONFIRMED_GRACE - timedelta(minutes=1)
    )
    lapsed_unconfirmed = BookingRequest(
        id=uuid4(),
        clinic_id=test_clinic.id,
        professional_id=staff.id,
        start_time=now + timedelta(days=1),
        end_time=now + timedelta(days=1, minutes=30),
        status="pending_confirmation",
        reason="checkup",
        confirmation_deadline=now - timedelta(minutes=1),
        contact_name="Unconfirmed",
        contact_email="unconfirmed@example.invalid",
        token_hash=uuid4().hex,
    )
    db_session.add(lapsed_unconfirmed)
    await db_session.commit()

    ids = (within.id, lapsed.id, lapsed_unconfirmed.id)
    expected_decided = lapsed.start_time + CONFIRMED_GRACE
    await cleanup()
    db_session.expire_all()

    still_open, now_expired, unconfirmed_expired = [
        await db_session.get(BookingRequest, row_id) for row_id in ids
    ]
    assert still_open.status == "confirmed" and still_open.decided_at is None
    assert now_expired.status == "expired"
    assert now_expired.decided_at == expected_decided
    assert now_expired.token_hash is None
    assert unconfirmed_expired.status == "expired"


@pytest.mark.asyncio
async def test_past_slot_confirmed_does_not_block_active_patient_limit(
    client, db_session, auth_headers, test_clinic, open_hours
):
    staff = await professional(db_session, test_clinic.id)
    config = await configure(db_session, test_clinic.id, staff.id)
    config.active_patient_limit = 1
    await db_session.commit()
    now = datetime.now(UTC)
    past = await _confirmed(db_session, test_clinic.id, staff.id, now - timedelta(hours=2))
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}

    # Still visible in the pending inbox during the grace window...
    pending = await client.get(URL, headers=headers)
    assert pending.status_code == 200
    assert [row["id"] for row in pending.json()["data"]] == [str(past.id)]

    # ...yet does not consume active_patient_limit=1, so the same contact can submit a new request.
    new_start = tomorrow_at(10)
    fresh = BookingRequest(
        id=uuid4(),
        clinic_id=test_clinic.id,
        professional_id=staff.id,
        start_time=new_start,
        end_time=new_start + timedelta(minutes=30),
        status="pending_confirmation",
        reason="checkup",
        confirmation_deadline=now + timedelta(minutes=10),
        contact_name="Synthetic Caller",
        contact_email=past.contact_email,
        contact_phone=past.contact_phone,
    )
    await reserve(db_session, test_clinic.id, config, fresh, now)
    await db_session.commit()

    # A second live hold for the same contact is still blocked by active_patient_limit=1.
    second_start = tomorrow_at(11)
    second = BookingRequest(
        id=uuid4(),
        clinic_id=test_clinic.id,
        professional_id=staff.id,
        start_time=second_start,
        end_time=second_start + timedelta(minutes=30),
        status="pending_confirmation",
        reason="checkup",
        confirmation_deadline=now + timedelta(minutes=10),
        contact_name="Synthetic Caller",
        contact_email=past.contact_email,
        contact_phone=past.contact_phone,
    )
    with pytest.raises(BookingConflictError, match=PATIENT_LIMIT_REACHED):
        await reserve(db_session, test_clinic.id, config, second, now)
