"""A missed appointment is not a patient's first visit (#1316).

``get_first_visits`` took each patient's earliest appointment that was
not cancelled, so a no-show counted. A new patient who missed the first
booking was counted as new in the period of the missed appointment and
not in the period of the real first visit, while ``visit_frequency``
(``/reports/patients/visits``) counted them in the other period.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User
from app.modules.agenda.models import Appointment
from app.modules.patients.models import Patient
from app.modules.reports.services.patients import PatientStatsService
from app.modules.reports.services.scheduling import SchedulingReportService

EARLY = (date(2026, 11, 1), date(2026, 11, 10))
LATE = (date(2026, 11, 11), date(2026, 11, 30))


@pytest.mark.asyncio
async def test_no_show_is_not_the_first_visit(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
):
    dentist = User(
        email=f"d-{uuid4().hex[:8]}@test.clinic", password_hash="x", first_name="D", last_name="E"
    )
    db_session.add(dentist)
    await db_session.flush()
    # The patient misses the first booking (3 Nov) and comes on 20 Nov.
    for day, status in ((3, "no_show"), (20, "completed")):
        start = datetime(2026, 11, day, 9, tzinfo=UTC)
        db_session.add(
            Appointment(
                clinic_id=test_clinic.id,
                patient_id=test_patient.id,
                professional_id=dentist.id,
                cabinet="Gabinete 1",
                start_time=start,
                end_time=start + timedelta(hours=1),
                status=status,
            )
        )
    await db_session.commit()

    cid = test_clinic.id
    first = [
        (await SchedulingReportService.get_first_visits(db_session, cid, *r))["new_patients"]
        for r in (EARLY, LATE)
    ]
    visits = [
        (await PatientStatsService.visit_frequency(db_session, cid, *r))["new_patients"]
        for r in (EARLY, LATE)
    ]
    assert first == [0, 1]
    # Both "new patients" figures agree.
    assert first == visits
