"""Clinic-local latest online start, using synthetic data."""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from booking_helpers import configure, professional
from test_booking_rules import request

from app.core.settings.service import ClinicSettingsService
from app.modules.online_booking.exceptions import BookingConflictError
from app.modules.online_booking.service import reserve, slots
from app.modules.schedules.services.availability import AvailabilityService, ResolvedRange
from app.modules.schedules.services.clinic_hours import ClinicHoursService

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


@pytest.mark.parametrize(
    "value,status",
    [(None, 200), (0, 200), (1439, 200), (-1, 422), (1440, 422), (True, 422), ("1110", 422)],
)
async def test_validation(client, auth_headers, test_clinic, value, status):
    response = await client.patch(
        "/api/v1/settings/online_booking",
        headers=auth_headers,
        json={"values": {"latest_start_monday_minutes": value}},
    )
    assert response.status_code == status, response.text


@pytest.mark.asyncio
async def test_limits_and_manual_reservation(db_session, test_clinic, monkeypatch):
    async def resolve(db, clinic_id, start, end, professional_id=None):
        return "UTC", [
            ResolvedRange(
                start=datetime.combine(start, time(18, 30), UTC) + timedelta(minutes=offset),
                end=datetime.combine(start, time(20), UTC),
                state="open",
            )
            for offset in (0, 1)
        ]

    monkeypatch.setattr(AvailabilityService, "resolve", resolve)
    test_clinic.timezone = "UTC"
    await db_session.commit()
    now = datetime.now(UTC)
    day = (now + timedelta(days=2)).date()
    pro = await professional(db_session, test_clinic.id)
    config = await configure(db_session, test_clinic.id, pro.id)
    config.slot_minutes = 5
    await db_session.commit()
    before = await slots(db_session, test_clinic.id, config, day, now, 60)
    key = f"latest_start_{DAYS[day.weekday()]}_minutes"
    await ClinicSettingsService.update(db_session, test_clinic.id, "online_booking", {key: 1110})
    after = await slots(db_session, test_clinic.id, config, day, now, 60)
    at = datetime.combine(day, time(18, 30), UTC)
    assert at in before and at in after
    assert at + timedelta(minutes=1) in before and at + timedelta(minutes=1) not in after
    assert after == [v for v in before if v.hour * 60 + v.minute <= 1110]
    with pytest.raises(BookingConflictError):
        await reserve(
            db_session,
            test_clinic.id,
            config,
            request(test_clinic.id, at + timedelta(minutes=1)),
            now,
        )
    await ClinicSettingsService.update(db_session, test_clinic.id, "online_booking", {key: None})
    assert await slots(db_session, test_clinic.id, config, day, now, 60) == before


@pytest.mark.asyncio
async def test_each_day_and_clinic_isolation(db_session, test_clinic, open_hours):
    test_clinic.timezone = "UTC"
    await db_session.commit()
    now = datetime.now(UTC)
    pro = await professional(db_session, test_clinic.id)
    config = await configure(db_session, test_clinic.id, pro.id)
    config.slot_minutes = 30
    await db_session.commit()
    values = {
        f"latest_start_{day}_minutes": 60 * (day_index + 8) for day_index, day in enumerate(DAYS)
    }
    await ClinicSettingsService.update(db_session, test_clinic.id, "online_booking", values)
    for offset in range(1, 8):
        day = (now + timedelta(days=offset)).date()
        found = await slots(db_session, test_clinic.id, config, day, now)
        assert (
            found[-1].hour * 60 + found[-1].minute
            == values[f"latest_start_{DAYS[day.weekday()]}_minutes"]
        )


@pytest.mark.parametrize("day", [datetime(2027, 3, 28).date(), datetime(2027, 10, 31).date()])
async def test_dst_wall_clock(db_session, test_clinic, monkeypatch, day):
    zone = ZoneInfo("Europe/Madrid")

    async def timezone(*args):
        return "Europe/Madrid"

    async def resolve(db, clinic_id, start, end, professional_id=None):
        return "Europe/Madrid", [
            ResolvedRange(
                start=datetime.combine(day, time.min, zone),
                end=datetime.combine(day + timedelta(days=1), time.min, zone),
                state="open",
            )
        ]

    monkeypatch.setattr(ClinicHoursService, "get_clinic_timezone", timezone)
    monkeypatch.setattr(AvailabilityService, "resolve", resolve)
    pro = await professional(db_session, test_clinic.id)
    config = await configure(db_session, test_clinic.id, pro.id)
    config.slot_minutes = 30
    config.window_days = 30
    await db_session.commit()
    await ClinicSettingsService.update(
        db_session, test_clinic.id, "online_booking", {"latest_start_sunday_minutes": 1110}
    )
    starts = await slots(
        db_session,
        test_clinic.id,
        config,
        day,
        datetime.combine(day - timedelta(days=1), time.min, UTC),
        60,
    )
    assert max(x.astimezone(zone).hour * 60 + x.astimezone(zone).minute for x in starts) == 1110


async def test_manage_link_rejects_late_start(
    client, db_session, test_clinic, test_patient, open_hours
):
    from booking_helpers import tomorrow_at
    from test_manage_links import setup, token_for, url

    test_clinic.timezone = "UTC"
    await db_session.commit()
    _, _, visit = await setup(db_session, test_clinic, test_patient)
    late = tomorrow_at(15)
    await ClinicSettingsService.update(
        db_session,
        test_clinic.id,
        "online_booking",
        {f"latest_start_{DAYS[late.weekday()]}_minutes": 14 * 60},
    )
    result = await client.post(
        url(test_clinic, "change"), json={"token": token_for(visit), "start_time": late.isoformat()}
    )
    assert result.status_code == 409, result.text


async def test_staff_accepts_late_start(client, db_session, auth_headers, test_clinic):
    from booking_helpers import tomorrow_at
    from test_accept_reschedule import _body, _confirmed

    test_clinic.timezone = "UTC"
    await db_session.commit()
    pro = await professional(db_session, test_clinic.id)
    await configure(db_session, test_clinic.id, pro.id)
    late = tomorrow_at(15)
    item = await _confirmed(db_session, test_clinic.id, pro.id, late)
    await ClinicSettingsService.update(
        db_session,
        test_clinic.id,
        "online_booking",
        {f"latest_start_{DAYS[late.weekday()]}_minutes": 14 * 60},
    )
    response = await client.post(
        f"/api/v1/online_booking/requests/{item.id}/accept", headers=auth_headers, json=_body(pro)
    )
    assert response.status_code == 200, response.text


async def test_permissions_and_clinic_isolation(
    client, db_session, auth_headers, test_clinic, monkeypatch
):
    from uuid import uuid4

    from app.core.auth.models import Clinic
    from app.core.settings import router as settings_router

    other = Clinic(id=uuid4(), name="Other synthetic", tax_id="SYNTHETIC-EU", settings={})
    db_session.add(other)
    await db_session.commit()
    await ClinicSettingsService.update(
        db_session, test_clinic.id, "online_booking", {"latest_start_monday_minutes": 1110}
    )
    assert (await ClinicSettingsService.get_values(db_session, other.id, "online_booking"))[
        "latest_start_monday_minutes"
    ] is None

    async def deny(*args):
        return False

    monkeypatch.setattr(settings_router, "has_permission_for", deny)
    read = await client.get("/api/v1/settings/online_booking", headers=auth_headers)
    assert read.status_code == 200 and read.json()["data"]["values"] == {}
    result = await client.patch(
        "/api/v1/settings/online_booking",
        headers=auth_headers,
        json={"values": {"latest_start_monday_minutes": 0}},
    )
    assert result.status_code == 403
    assert (await ClinicSettingsService.get_values(db_session, test_clinic.id, "online_booking"))[
        "latest_start_monday_minutes"
    ] == 1110
