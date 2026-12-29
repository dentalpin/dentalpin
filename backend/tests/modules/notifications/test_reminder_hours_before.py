"""Reminder lead time is validated on save, and one clinic can't stop the job (#1243)."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.modules.agenda.service import AppointmentService
from app.modules.notifications import tasks
from app.modules.notifications.models import (
    ClinicNotificationSettings,
    CommunicationMessage,
    NotificationTemplate,
)
from app.modules.patients.models import Patient

URL = "/api/v1/notifications/settings"


def _reminder(**overrides) -> dict:
    return {"appointment_reminder": {"enabled": True, "auto_send": True, **overrides}}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "entry",
    [{"recall_mode": "hours"}] + [{"days_before": bad} for bad in (None, "14", 0, 61, 1.5, True)],
)
async def test_put_rejects_invalid_recall_timing(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic, entry: dict
):
    response = await client.put(
        URL, json={"settings": {"recall_reminder": entry}}, headers=auth_headers
    )
    assert response.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("days", [1, 14, 60])
async def test_put_preserves_recall_timing_on_partial_update(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic, days: int
):
    for entry in ({"recall_mode": "before_due", "days_before": days}, {"auto_send": False}):
        response = await client.put(
            URL, json={"settings": {"recall_reminder": entry}}, headers=auth_headers
        )
        assert response.status_code == 200
    assert response.json()["data"]["settings"]["recall_reminder"] == {
        "enabled": True,
        "auto_send": False,
        "recall_mode": "before_due",
        "days_before": days,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [None, "24", 0, -5, 169, 2.5, True])
async def test_put_rejects_invalid_hours_before(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic, bad
):
    response = await client.put(
        URL, json={"settings": _reminder(hours_before=bad)}, headers=auth_headers
    )
    assert response.status_code == 422, response.text

    stored = (await client.get(URL, headers=auth_headers)).json()["data"]["settings"]
    assert stored["appointment_reminder"]["hours_before"] == 24


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [None, "yes", 1])
async def test_put_rejects_invalid_switches(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic, bad
):
    response = await client.put(
        URL, json={"settings": {"welcome": {"enabled": bad}}}, headers=auth_headers
    )
    assert response.status_code == 422, response.text


@pytest.mark.asyncio
async def test_put_rejects_non_object_type_entry(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic
):
    response = await client.put(
        URL, json={"settings": {"appointment_reminder": 24}}, headers=auth_headers
    )
    assert response.status_code == 422, response.text


@pytest.mark.asyncio
@pytest.mark.parametrize("hours", [1, 48, 168])
async def test_put_accepts_valid_hours_before_and_keeps_partial_merge(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic, hours: int
):
    response = await client.put(
        URL, json={"settings": _reminder(hours_before=hours)}, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["settings"]["appointment_reminder"]["hours_before"] == hours

    # A partial entry doesn't reset the keys it leaves out to the schema defaults.
    response = await client.put(
        URL,
        json={"settings": {"appointment_reminder": {"auto_send": False}}},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    reminder = response.json()["data"]["settings"]["appointment_reminder"]
    assert reminder == {"enabled": True, "auto_send": False, "hours_before": hours}


async def _clinic_with_due_visit(db: AsyncSession, clinic: Clinic, config: dict) -> None:
    """Give ``clinic`` a reminder template, settings ``config`` and a visit in 3 h."""
    dentist = User(
        email=f"d-{uuid4().hex[:8]}@test.clinic", password_hash="x", first_name="D", last_name="E"
    )
    db.add(dentist)
    await db.flush()
    db.add(ClinicMembership(user_id=dentist.id, clinic_id=clinic.id, role="dentist"))
    patient = Patient(
        id=uuid4(), clinic_id=clinic.id, first_name="P", last_name="Q", email="p@example.com"
    )
    db.add(patient)
    db.add(
        NotificationTemplate(
            clinic_id=clinic.id,
            channel="email",
            template_key="appointment_reminder",
            locale="es",
            subject="Recordatorio",
            body_html="<p>{{patient_name}}</p>",
            is_system=False,
        )
    )
    existing = await db.scalar(
        select(ClinicNotificationSettings).where(ClinicNotificationSettings.clinic_id == clinic.id)
    )
    if existing:
        existing.settings = config
    else:
        db.add(ClinicNotificationSettings(clinic_id=clinic.id, settings=config))
    await db.flush()
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=3)
    await AppointmentService.create_appointment(
        db,
        clinic.id,
        {
            "patient_id": patient.id,
            "professional_id": dentist.id,
            "start_time": start,
            "end_time": start + timedelta(minutes=30),
        },
    )
    await db.commit()


async def _reminders(db: AsyncSession, clinic_id) -> int:
    rows = await db.scalars(
        select(CommunicationMessage).where(
            CommunicationMessage.clinic_id == clinic_id,
            CommunicationMessage.template_key == "appointment_reminder",
        )
    )
    return len(rows.all())


async def _run_job(db: AsyncSession, monkeypatch) -> None:
    @asynccontextmanager
    async def session():
        yield db

    monkeypatch.setattr(tasks, "async_session_maker", session)
    await tasks.process_appointment_reminders()


async def _two_clinics(
    db: AsyncSession, bad_config: dict, bad_first: bool
) -> tuple[Clinic, Clinic]:
    """A clinic with ``bad_config`` and a well-configured one, both with a due visit.

    The job walks clinics by ``clinic_id``; ``bad_first`` picks the ids (and
    the insert order, which is the heap order on unfixed code) so the bad
    clinic is reached before or after the good one.
    """
    low, high = sorted([uuid4(), uuid4()])
    bad_id, good_id = (low, high) if bad_first else (high, low)
    clinics = {
        bad_id: (Clinic(id=bad_id, name="Bad", tax_id="B0", address={}, settings={}), bad_config),
        good_id: (
            Clinic(id=good_id, name="Good", tax_id="B1", address={}, settings={}),
            _reminder(hours_before=24),
        ),
    }
    for clinic_id in (low, high):
        clinic, config = clinics[clinic_id]
        db.add(clinic)
        await db.flush()
        await _clinic_with_due_visit(db, clinic, config)
    return clinics[bad_id][0], clinics[good_id][0]


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_first", [True, False], ids=["bad_first", "good_first"])
@pytest.mark.parametrize("bad", [None, "24x", "", 0, -5, 0.5, [24], True])
async def test_stored_bad_hours_before_skips_only_that_clinic(
    db_session: AsyncSession, test_clinic: Clinic, monkeypatch, bad, bad_first: bool
):
    # A row saved before the PUT validated the value.
    bad_clinic, good_clinic = await _two_clinics(db_session, _reminder(hours_before=bad), bad_first)
    bad_id, good_id = bad_clinic.id, good_clinic.id

    await _run_job(db_session, monkeypatch)

    assert await _reminders(db_session, good_id) == 1
    assert await _reminders(db_session, bad_id) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [12.5, "24", " 6 ", 200])
async def test_stored_legacy_hours_before_that_worked_still_reminds(
    db_session: AsyncSession, test_clinic: Clinic, monkeypatch, legacy
):
    # The old page saved Number(v) and the API took any value; these built a
    # valid window before #1243 and must keep sending (visit is 3 h away).
    clinic, other = await _two_clinics(db_session, _reminder(hours_before=legacy), True)
    clinic_id, other_id = clinic.id, other.id

    await _run_job(db_session, monkeypatch)

    assert await _reminders(db_session, clinic_id) == 1
    assert await _reminders(db_session, other_id) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_first", [True, False], ids=["bad_first", "good_first"])
async def test_one_clinic_failing_does_not_stop_the_others(
    db_session: AsyncSession, test_clinic: Clinic, monkeypatch, bad_first: bool
):
    bad_clinic, good_clinic = await _two_clinics(db_session, _reminder(hours_before=24), bad_first)
    bad_id, good_id = bad_clinic.id, good_clinic.id

    real = tasks.appointment_when_context

    def explode_for_bad_clinic(start, clinic, locale):
        if clinic is not None and clinic.id == bad_id:
            raise RuntimeError("broken clinic data")
        return real(start, clinic, locale)

    monkeypatch.setattr(tasks, "appointment_when_context", explode_for_bad_clinic)

    await _run_job(db_session, monkeypatch)

    assert await _reminders(db_session, good_id) == 1
    assert await _reminders(db_session, bad_id) == 0


@pytest.mark.parametrize(
    ("instant", "last_due"),
    [
        ("2026-03-27T08:59", "2026-03-27T22:59"),
        ("2026-03-27T09:00", "2026-03-30T21:59"),
        ("2026-03-28T15:00", "2026-03-30T21:59"),
        ("2026-03-30T08:00", "2026-03-31T21:59"),
        ("2026-10-23T08:00", "2026-10-26T22:59"),
    ],
)
def test_local_cutoff(instant, last_due):
    from datetime import time
    from zoneinfo import ZoneInfo

    from app.modules.notifications.open_days import due_through

    local = (
        datetime.fromisoformat(instant).replace(tzinfo=UTC).astimezone(ZoneInfo("Europe/Madrid"))
    )
    dates = (local.date() + timedelta(days=i) for i in range(7))
    end = due_through(local, 1, time(10), (d for d in dates if d.weekday() < 5))
    assert end.isoformat(timespec="minutes") == last_due + "+00:00"


@pytest.mark.asyncio
async def test_holiday_and_special_opening(db_session, test_clinic):
    from datetime import date, time

    from app.modules.notifications.open_days import reminder_window_end
    from app.modules.schedules.models import ClinicOverride, ClinicWeeklySchedule, ScheduleShift

    clinic_id = test_clinic.id
    friday = datetime(2026, 3, 27, 11, tzinfo=UTC)
    monday = date(2026, 3, 30)
    saturday = date(2026, 3, 28)
    db_session.add(
        ClinicWeeklySchedule(
            clinic_id=clinic_id,
            shifts=[
                ScheduleShift(weekday=d, start_time=time(9), end_time=time(17)) for d in range(5)
            ],
        )
    )
    db_session.add(
        ClinicOverride(clinic_id=clinic_id, start_date=saturday, end_date=monday, kind="closed")
    )
    await db_session.flush()
    assert (await reminder_window_end(db_session, clinic_id, friday, 1, "10:00")).day == 31
    sunday = date(2026, 3, 29)
    db_session.add(
        ClinicOverride(
            clinic_id=clinic_id,
            start_date=sunday,
            end_date=sunday,
            kind="custom_hours",
            shifts=[ScheduleShift(shift_date=sunday, start_time=time(9), end_time=time(12))],
        )
    )
    await db_session.flush()
    assert (await reminder_window_end(db_session, clinic_id, friday, 1, "10:00")).day == 29
    assert (await reminder_window_end(db_session, clinic_id, friday, 2, "10:00")).day == 31


@pytest.mark.asyncio
async def test_open_day_repeated_sweeps(db_session, test_clinic, monkeypatch):
    from datetime import time

    from app.modules.schedules.models import ClinicWeeklySchedule, ScheduleShift

    clinic_id = test_clinic.id
    db_session.add(
        ClinicWeeklySchedule(
            clinic_id=clinic_id,
            shifts=[
                ScheduleShift(weekday=d, start_time=time(9), end_time=time(17)) for d in range(7)
            ],
        )
    )
    config = _reminder(
        hours_before=1, reminder_mode="open_days", open_days_before=1, send_at="00:00"
    )
    await _clinic_with_due_visit(db_session, test_clinic, config)
    await _run_job(db_session, monkeypatch)
    await _run_job(db_session, monkeypatch)
    assert await _reminders(db_session, clinic_id) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid", [{"send_at": "24:00"}, {"open_days_before": 0}, {"reminder_mode": "unknown"}]
)
async def test_bad_calendar_settings(client, auth_headers, test_clinic, invalid):
    response = await client.put(URL, json={"settings": _reminder(**invalid)}, headers=auth_headers)
    assert response.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["schedules_unavailable", "no_weekly_hours", "empty_week"])
async def test_missing_calendar_rejects_and_falls_back(
    client, auth_headers, db_session, test_clinic, monkeypatch, caplog, reason
):
    from app.core.plugins import module_registry
    from app.modules.schedules.models import ClinicWeeklySchedule

    cid = test_clinic.id
    if reason == "schedules_unavailable":
        active = module_registry.is_active
        monkeypatch.setattr(
            module_registry, "is_active", lambda name: name != "schedules" and active(name)
        )

        def unexpected_lookup(*args):
            pytest.fail("Inactive schedules must not be queried")

        monkeypatch.setattr(
            module_registry.get("schedules"), "get_clinic_calendar", unexpected_lookup
        )
    elif reason == "empty_week":
        db_session.add(ClinicWeeklySchedule(clinic_id=cid))
        await db_session.flush()
    status = "schedules_unavailable" if reason == "schedules_unavailable" else "no_weekly_hours"
    response = await client.get(URL, headers=auth_headers)
    assert response.json()["data"]["open_days_status"] == status
    config = _reminder(hours_before=4, reminder_mode="open_days", open_days_before=1)
    response = await client.put(URL, json={"settings": config}, headers=auth_headers)
    assert response.status_code == 422
    assert ("Schedules" if reason == "schedules_unavailable" else "weekly") in response.json()[
        "message"
    ]
    assert (
        await client.put(
            URL, json={"settings": _reminder(reminder_mode="hours")}, headers=auth_headers
        )
    ).status_code == 200
    await _clinic_with_due_visit(db_session, test_clinic, config)
    await _run_job(db_session, monkeypatch)
    assert "falling back to hours_before=4" in caplog.text
    assert await _reminders(db_session, cid) == 1


@pytest.mark.asyncio
async def test_late_booking_is_picked_up_at_night(
    client, auth_headers, db_session, test_clinic, monkeypatch
):
    from datetime import time

    from app.modules.agenda.models import Appointment
    from app.modules.schedules.models import ClinicWeeklySchedule, ScheduleShift

    cid = test_clinic.id
    test_clinic.timezone = "Europe/Madrid"
    db_session.add(
        ClinicWeeklySchedule(
            clinic_id=cid,
            shifts=[
                ScheduleShift(weekday=d, start_time=time(9), end_time=time(17)) for d in range(5)
            ],
        )
    )
    await db_session.flush()
    config = _reminder(
        hours_before=1, reminder_mode="open_days", open_days_before=1, send_at="10:00"
    )
    response = await client.put(URL, json={"settings": config}, headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["data"]["open_days_status"] == "available"

    class Clock(datetime):
        instant = datetime(2026, 3, 27, 9, tzinfo=UTC)

        @classmethod
        def now(cls, tz=None):
            return cls.instant.astimezone(tz)

    monkeypatch.setattr(tasks, "datetime", Clock)
    await _run_job(db_session, monkeypatch)
    assert await _reminders(db_session, cid) == 0
    # Booking arrives on Saturday evening, after Friday's cutoff.
    Clock.instant = datetime(2026, 3, 28, 22, 30, tzinfo=UTC)
    await _clinic_with_due_visit(db_session, test_clinic, config)
    visit = await db_session.scalar(select(Appointment).where(Appointment.clinic_id == cid))
    visit.start_time = datetime(2026, 3, 30, 9, tzinfo=UTC)
    visit.end_time = visit.start_time + timedelta(minutes=30)
    visit.created_at = Clock.instant
    await db_session.commit()
    Clock.instant += timedelta(minutes=5)
    await _run_job(db_session, monkeypatch)
    assert await _reminders(db_session, cid) == 1
    await _run_job(db_session, monkeypatch)
    assert await _reminders(db_session, cid) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [12.5, "24", 200])
async def test_open_days_sweep_survives_a_legacy_hours_before(
    client, auth_headers, db_session, test_clinic, monkeypatch, legacy
):
    """A legacy ``hours_before`` must not stop an open-days clinic's reminders.

    A partial PUT that only switches the mode returns 200 and keeps the old
    ``hours_before``; the sweep must parse just the calendar keys.
    """
    from datetime import time

    from app.modules.agenda.models import Appointment
    from app.modules.schedules.models import ClinicWeeklySchedule, ScheduleShift

    cid = test_clinic.id
    test_clinic.timezone = "Europe/Madrid"
    db_session.add(
        ClinicWeeklySchedule(
            clinic_id=cid,
            shifts=[
                ScheduleShift(weekday=d, start_time=time(9), end_time=time(17)) for d in range(5)
            ],
        )
    )
    await _clinic_with_due_visit(db_session, test_clinic, _reminder(hours_before=legacy))
    visit = await db_session.scalar(select(Appointment).where(Appointment.clinic_id == cid))
    visit.start_time = datetime(2026, 3, 30, 9, tzinfo=UTC)
    visit.end_time = visit.start_time + timedelta(minutes=30)
    await db_session.commit()

    response = await client.put(
        URL,
        json={"settings": {"appointment_reminder": {"reminder_mode": "open_days"}}},
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text

    class Clock(datetime):
        # Friday 10:30 in Madrid: Monday's visit is due.
        instant = datetime(2026, 3, 27, 9, 30, tzinfo=UTC)

        @classmethod
        def now(cls, tz=None):
            return cls.instant.astimezone(tz)

    monkeypatch.setattr(tasks, "datetime", Clock)
    await _run_job(db_session, monkeypatch)
    assert await _reminders(db_session, cid) == 1
