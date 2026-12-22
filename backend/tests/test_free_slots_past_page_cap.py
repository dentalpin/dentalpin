"""``find_free_slots`` subtracts every booking, not only the first 500.

It read the professional's appointments with one ``list_appointments`` call,
which caps a page at 500 rows, and ignored ``total``. With more than 500
bookings in the searched days, the ones past the 500th were never subtracted
and their times were offered to the copilot as free.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.modules.agenda.models import Appointment
from app.modules.patients.models import Patient
from app.modules.schedules import tools
from app.modules.schedules.services.availability import AvailabilityService

DAY = date(2031, 3, 3)
SLOT = timedelta(minutes=30)
BOOKINGS = 501  # one more than a page of list_appointments
OPEN_START = datetime(2031, 3, 3, 8, 0, tzinfo=UTC)
OPEN_END = OPEN_START + BOOKINGS * SLOT  # fully booked, back to back


@pytest.mark.asyncio
async def test_bookings_past_the_500th_are_not_offered(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient, monkeypatch
):
    test_clinic.timezone = "UTC"
    dentist = User(
        email=f"d-{uuid4().hex[:8]}@test.clinic", password_hash="x", first_name="D", last_name="E"
    )
    db_session.add(dentist)
    await db_session.flush()
    db_session.add(ClinicMembership(user_id=dentist.id, clinic_id=test_clinic.id, role="dentist"))
    # Inserted directly: 501 trips through create_appointment take ~20 s.
    db_session.add_all(
        Appointment(
            clinic_id=test_clinic.id,
            patient_id=test_patient.id,
            professional_id=dentist.id,
            start_time=OPEN_START + i * SLOT,
            end_time=OPEN_START + (i + 1) * SLOT,
            status="scheduled",
        )
        for i in range(BOOKINGS)
    )
    await db_session.commit()

    async def resolve(db, clinic_id, start, end, professional_id=None):
        return "UTC", [SimpleNamespace(start=OPEN_START, end=OPEN_END, state="open")]

    monkeypatch.setattr(AvailabilityService, "resolve", staticmethod(resolve))
    ctx = SimpleNamespace(db=db_session, clinic_id=test_clinic.id)
    result = await tools._find_free_slots(
        ctx,
        tools.FreeSlotsArgs(professional_id=dentist.id, date_from=DAY, days_ahead=14),
    )
    assert result["free_windows"] == []
