"""Free times offered to reception in the accept calendar."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from booking_helpers import appointment, configure, professional

from app.modules.online_booking.models import BookingRequest


def _tomorrow_midnight() -> datetime:
    return (datetime.now(UTC) + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )


async def _request(db, clinic_id, professional_id, start) -> BookingRequest:
    item = BookingRequest(
        id=uuid4(),
        clinic_id=clinic_id,
        professional_id=professional_id,
        start_time=start,
        end_time=start + timedelta(minutes=30),
        status="confirmed",
        reason="checkup",
        confirmation_deadline=datetime.now(UTC),
        contact_name="Synthetic Person",
    )
    db.add(item)
    await db.commit()
    return item


@pytest.mark.asyncio
async def test_free_slots_exclude_busy_times_but_not_the_request_itself(
    client, db_session, auth_headers, test_clinic, open_hours
):
    staff = await professional(db_session, test_clinic.id)
    other = await professional(db_session, test_clinic.id)
    await configure(db_session, test_clinic.id, staff.id)
    day = _tomorrow_midnight()
    # Busy 09:00-09:30 for the professional, 10:00-10:30 for someone else.
    db_session.add_all(
        [
            appointment(test_clinic.id, staff.id, day + timedelta(hours=9)),
            appointment(test_clinic.id, other.id, day + timedelta(hours=10)),
        ]
    )
    # The request being reviewed holds 11:00 itself: it must stay offered.
    item = await _request(db_session, test_clinic.id, staff.id, day + timedelta(hours=11))
    await db_session.commit()
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}

    response = await client.get(
        f"/api/v1/online_booking/requests/{item.id}/free-slots",
        headers=headers,
        params={"professional_id": str(staff.id), "from_day": day.date().isoformat(), "days": 1},
    )
    assert response.status_code == 200, response.text
    starts = {datetime.fromisoformat(s) for s in response.json()["data"]["slots"]}
    assert day + timedelta(hours=9) not in starts
    assert day + timedelta(hours=9, minutes=30) in starts
    assert day + timedelta(hours=10) in starts  # another professional's visit, no cabinet
    assert day + timedelta(hours=11) in starts

    # Unknown professional is refused; another clinic's request is not found.
    bad = await client.get(
        f"/api/v1/online_booking/requests/{item.id}/free-slots",
        headers=headers,
        params={"professional_id": str(uuid4()), "from_day": day.date().isoformat()},
    )
    assert bad.status_code == 422, bad.text
    missing = await client.get(
        f"/api/v1/online_booking/requests/{uuid4()}/free-slots",
        headers=headers,
        params={"professional_id": str(staff.id), "from_day": day.date().isoformat()},
    )
    assert missing.status_code == 404, missing.text
