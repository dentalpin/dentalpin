"""The clinic week uses the exact day or the first day of the target month."""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.patients.models import Patient
from app.modules.recalls.models import Recall
from app.modules.recalls.service import RecallService


def _recall(
    clinic: Clinic,
    patient: Patient,
    due_month: date,
    due_date: date | None,
    status: str = "pending",
) -> Recall:
    return Recall(
        id=uuid4(),
        clinic_id=clinic.id,
        patient_id=patient.id,
        due_month=due_month,
        due_date=due_date,
        reason="checkup",
        status=status,
    )


@pytest.mark.asyncio
async def test_due_this_week_is_the_monday_to_sunday_week_near_month_end(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> None:
    nov, dec = date(2026, 11, 1), date(2026, 12, 1)
    db_session.add_all(
        [
            # Counted: dated inside Mon 23 .. Sun 29 November.
            _recall(test_clinic, test_patient, nov, date(2026, 11, 23)),
            _recall(test_clinic, test_patient, nov, date(2026, 11, 29)),
            # Not counted: month-only, the Sunday before, the Monday after,
            # next month, and a closed recall dated this week.
            _recall(test_clinic, test_patient, nov, None),
            _recall(test_clinic, test_patient, nov, None),
            _recall(test_clinic, test_patient, nov, date(2026, 11, 22)),
            _recall(test_clinic, test_patient, nov, date(2026, 11, 30)),
            _recall(test_clinic, test_patient, dec, None),
            _recall(test_clinic, test_patient, dec, date(2026, 12, 2)),
            _recall(test_clinic, test_patient, nov, date(2026, 11, 25), status="done"),
        ]
    )
    await db_session.commit()

    # Thursday 26 November: today + 7 used to reach into December.
    stats = await RecallService.dashboard_stats(
        db_session, test_clinic.id, today=date(2026, 11, 26)
    )

    assert stats["due_this_week"] == 2
    assert stats["due_this_month"] == 6


@pytest.mark.asyncio
async def test_due_this_week_spans_the_month_boundary(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> None:
    dec, jan = date(2026, 12, 1), date(2027, 1, 1)
    db_session.add_all(
        [
            # Week of Wed 30 December: Mon 28 December .. Sun 3 January.
            _recall(test_clinic, test_patient, dec, date(2026, 12, 28)),
            _recall(test_clinic, test_patient, jan, date(2027, 1, 3)),
            _recall(test_clinic, test_patient, jan, date(2027, 1, 4)),
            _recall(test_clinic, test_patient, dec, None),
            _recall(test_clinic, test_patient, jan, None),
            _recall(test_clinic, test_patient, jan, None, status="contacted_no_answer"),
            _recall(test_clinic, test_patient, jan, None, status="contacted_scheduled"),
        ]
    )
    await db_session.commit()

    stats = await RecallService.dashboard_stats(
        db_session, test_clinic.id, today=date(2026, 12, 30)
    )

    assert stats["due_this_week"] == 4


@pytest.mark.asyncio
async def test_conversion_counts_contacted_recalls_once_in_selected_month(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> None:
    month = date(2026, 11, 1)
    rows = [
        _recall(test_clinic, test_patient, month, None, status)
        for status in (
            "contacted_scheduled",
            "done",
            "contacted_declined",
            "contacted_no_answer",
            "pending",
            "cancelled",
            "done",
        )
    ]
    rows[1].contact_attempt_count = 3
    rows[3].contact_attempt_count = 2
    db_session.add_all(rows)
    await db_session.commit()
    today = date(2026, 11, 24)
    stats = await RecallService.dashboard_stats(
        db_session, test_clinic.id, today=today, month=month
    )
    assert stats["conversion_rate"] == 0.5
    stats = await RecallService.dashboard_stats(
        db_session, test_clinic.id, today=today, month=date(2026, 12, 1)
    )
    assert stats["conversion_rate"] is None
    rows[0].status = "pending"
    rows[1].status = "cancelled"
    await db_session.commit()
    stats = await RecallService.dashboard_stats(
        db_session, test_clinic.id, today=today, month=month
    )
    assert stats["conversion_rate"] == 0.0


@pytest.mark.asyncio
async def test_expired_bookings_return_to_queue_only_without_a_link(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient, monkeypatch
) -> None:
    from datetime import UTC, datetime, timedelta

    from app.core.auth.models import ClinicMembership
    from app.modules.agenda.models import Appointment
    from app.modules.recalls.service import RecallFilters

    today = date(2026, 11, 26)
    month = today.replace(day=1)

    async def clinic_today(db, clinic_id):
        return today

    monkeypatch.setattr("app.modules.recalls.service.clinic_today_for", clinic_today)
    professional = await db_session.scalar(
        select(ClinicMembership.user_id).where(ClinicMembership.clinic_id == test_clinic.id)
    )
    start = datetime(2026, 11, 27, 9, tzinfo=UTC)
    appointment = Appointment(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        professional_id=professional,
        start_time=start,
        end_time=start + timedelta(minutes=30),
    )
    db_session.add(appointment)
    await db_session.flush()
    rows = [
        _recall(test_clinic, test_patient, target, day, "contacted_scheduled")
        for target, day in (
            (month, date(2026, 11, 25)),
            (month, date(2026, 11, 25)),
            (month, today),
            (month, date(2026, 11, 27)),
            (month, None),
            (date(2026, 10, 1), None),
        )
    ]
    rows[1].linked_appointment_id = appointment.id
    db_session.add_all(rows)
    await db_session.commit()
    for filters, expected in (
        (RecallFilters(status="to_call", month=month), [rows[0]]),
        (RecallFilters(status="to_call", overdue=True, month=month), [rows[5], rows[0]]),
        (RecallFilters(overdue=True), [rows[5], rows[0]]),
    ):
        result, total = await RecallService.list(db_session, test_clinic.id, filters)
        assert result == expected
        assert total == len(expected)
    stats = await RecallService.dashboard_stats(db_session, test_clinic.id, today=today)
    assert stats["due_this_week"] == stats["due_this_month"] == 1
    assert stats["overdue"] == 2
    assert stats["scheduled_this_month"] == 4
    assert stats["conversion_rate"] == 0.8


@pytest.mark.asyncio
async def test_conversion_includes_attempted_cancelled_recall(
    db_session, test_clinic, test_patient
):
    month = date(2026, 11, 1)
    completed = _recall(test_clinic, test_patient, month, None, "done")
    cancelled = _recall(test_clinic, test_patient, month, None, "cancelled")
    completed.contact_attempt_count = 1
    cancelled.contact_attempt_count = 1
    db_session.add_all([completed, cancelled])
    await db_session.commit()
    stats = await RecallService.dashboard_stats(
        db_session, test_clinic.id, today=date(2026, 11, 24), month=month
    )
    assert stats["conversion_rate"] == 0.5


@pytest.mark.asyncio
async def test_conversion_recognizes_contacted_status_prefix(db_session, test_clinic, test_patient):
    month = date(2026, 11, 1)
    done = _recall(test_clinic, test_patient, month, None, "done")
    done.contact_attempt_count = 1
    contacted = _recall(test_clinic, test_patient, month, None, "contacted_other")
    db_session.add_all([done, contacted])
    await db_session.commit()
    stats = await RecallService.dashboard_stats(
        db_session, test_clinic.id, today=date(2026, 11, 24), month=month
    )
    assert stats["conversion_rate"] == 0.5
