"""Contact card counts and list/CSV filters share the same clinic-scoped rules."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from app.core.auth.models import Clinic
from app.modules.patients.models import Patient
from app.modules.recalls.models import Recall
from app.modules.recalls.service import RecallFilters, RecallService


def row(clinic, patient, month, day=None, status="pending"):
    return Recall(
        clinic_id=clinic.id,
        patient_id=patient.id,
        due_month=month,
        due_date=day,
        reason="checkup",
        status=status,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("today", [date(2026, 12, 30), date(2026, 11, 30)])
async def test_every_card_matches_its_list_across_months(
    db_session, test_clinic, test_patient, monkeypatch, today
):
    async def clinic_today(db, clinic_id):
        return today

    monkeypatch.setattr("app.modules.recalls.service.clinic_today_for", clinic_today)
    month = today.replace(day=1)
    next_month = (month + timedelta(days=32)).replace(day=1)
    start = today - timedelta(days=today.weekday())
    end = start + timedelta(days=6)
    rows = [row(test_clinic, test_patient, day.replace(day=1), day) for day in (start, end)]
    rows += [
        row(test_clinic, test_patient, month),
        row(test_clinic, test_patient, next_month),
        row(test_clinic, test_patient, month, today - timedelta(days=1)),
        row(test_clinic, test_patient, month, today, "done"),
    ]
    foreign = Clinic(id=uuid4(), name="Synthetic foreign", tax_id="SYNTHETIC-FA")
    db_session.add(foreign)
    await db_session.flush()
    for clinic, status, dnc in [
        (foreign, "active", False),
        (test_clinic, "archived", False),
        (test_clinic, "active", True),
    ]:
        patient = Patient(
            clinic_id=clinic.id,
            first_name="Synthetic",
            last_name="Excluded",
            status=status,
            do_not_contact=dnc,
        )
        db_session.add(patient)
        await db_session.flush()
        rows.append(row(clinic, patient, month, today))
    db_session.add_all(rows)
    await db_session.commit()
    stats = await RecallService.dashboard_stats(db_session, test_clinic.id, today=today)
    for key, filters, expected in [
        (
            "due_this_week",
            RecallFilters(month=month, status="to_call", due_from=start, due_to=end),
            2 + int(start <= today - timedelta(days=1) <= end),
        ),
        ("due_this_month", RecallFilters(month=month, status="to_call"), 3),
        (
            "overdue",
            RecallFilters(month=next_month, overdue=True, status="to_call"),
            sum(day < today for day in (start, end, today - timedelta(days=1))),
        ),
        ("due_next_month", RecallFilters(month=next_month, status="to_call"), 2),
    ]:
        items, total = await RecallService.list(db_session, test_clinic.id, filters)
        assert stats[key] == total == len(items) == expected
        if key == "due_this_week":
            assert all(item.due_date is not None for item in items)
    for filters in [
        RecallFilters(month=next_month, due_from=start, status="to_call"),
        RecallFilters(month=month, due_to=end, status="to_call"),
    ]:
        items, _ = await RecallService.list(db_session, test_clinic.id, filters)
        assert all(item.due_date is not None for item in items)
        assert {item.id for item in items} >= {rows[0].id, rows[1].id}


@pytest.mark.asyncio
@pytest.mark.parametrize("zone", ["Pacific/Kiritimati", "America/Los_Angeles"])
async def test_week_uses_clinic_date_at_utc_year_boundary(
    db_session, test_clinic, test_patient, monkeypatch, zone
):
    instant = datetime(2027, 1, 3, 12, tzinfo=UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz)

    monkeypatch.setattr("app.modules.recalls.service.datetime", Clock)
    test_clinic.timezone = zone
    db_session.add_all(
        [
            row(test_clinic, test_patient, date(2027, 1, 1), date(2027, 1, 3)),
            row(test_clinic, test_patient, date(2027, 1, 1), date(2027, 1, 4)),
            row(test_clinic, test_patient, date(2027, 1, 1)),
        ]
    )
    await db_session.commit()
    today = instant.astimezone(ZoneInfo(zone)).date()
    start = today - timedelta(days=today.weekday())
    stats = await RecallService.dashboard_stats(db_session, test_clinic.id)
    assert stats["due_this_week"] == 1
    assert (
        stats["due_this_week"]
        == (
            await RecallService.list(
                db_session,
                test_clinic.id,
                RecallFilters(status="to_call", due_from=start, due_to=start + timedelta(days=6)),
            )
        )[1]
    )


@pytest.mark.asyncio
async def test_exact_bounds_ignore_month_in_list_and_csv(
    client, auth_headers, db_session, test_clinic, test_patient
):
    import csv
    import io

    december, january = date(2026, 12, 1), date(2027, 1, 1)
    db_session.add_all(
        [
            row(test_clinic, test_patient, december, date(2026, 12, 28)),
            row(test_clinic, test_patient, january, date(2027, 1, 3)),
            row(test_clinic, test_patient, january, date(2027, 1, 4)),
            row(test_clinic, test_patient, december),
            row(test_clinic, test_patient, january),
        ]
    )
    await db_session.commit()
    params = {
        "month": "2026-11-01",
        "due_from": "2026-12-28",
        "due_to": "2027-01-03",
        "status": "to_call",
    }
    listed = await client.get("/api/v1/recalls/", headers=auth_headers, params=params)
    exported = await client.get("/api/v1/recalls/export.csv", headers=auth_headers, params=params)
    assert listed.status_code == exported.status_code == 200
    assert listed.json()["total"] == len(list(csv.DictReader(io.StringIO(exported.text)))) == 2
    assert all(r["due_date"] for r in listed.json()["data"])
