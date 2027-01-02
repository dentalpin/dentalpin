"""Cabinet utilization only counts completed appointment duration (#1318).

``get_hours_by_professional`` sums duration only for completed appointments,
whereas ``get_cabinet_utilization`` summed all statuses including cancelled
and no-show visits. Both cards must agree on chair time actually used.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User
from app.modules.agenda.models import Appointment
from app.modules.patients.models import Patient
from app.modules.reports.services.scheduling import SchedulingReportService

DAY = date(2026, 3, 10)
START = datetime(2026, 3, 10, 9, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_cabinet_utilization_excludes_cancelled_and_no_show_minutes(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
):
    dentist = User(
        email=f"dentist-{uuid4().hex[:8]}@test.clinic",
        password_hash="x",
        first_name="Dra",
        last_name="Uno",
    )
    db_session.add(dentist)
    await db_session.flush()

    for idx, status in enumerate(("completed", "cancelled", "no_show")):
        slot_start = START + timedelta(hours=idx)
        db_session.add(
            Appointment(
                clinic_id=test_clinic.id,
                patient_id=test_patient.id,
                professional_id=dentist.id,
                cabinet="Gabinete 1",
                start_time=slot_start,
                end_time=slot_start + timedelta(hours=1),
                status=status,
            )
        )
    await db_session.commit()

    by_prof = await SchedulingReportService.get_hours_by_professional(
        db_session, test_clinic.id, DAY, DAY
    )
    by_cab = await SchedulingReportService.get_cabinet_utilization(
        db_session, test_clinic.id, DAY, DAY
    )

    assert len(by_prof) == 1
    assert by_prof[0]["appointment_count"] == 3
    assert by_prof[0]["completed_count"] == 1
    assert by_prof[0]["total_minutes"] == 60
    assert by_prof[0]["total_hours"] == 1.0

    assert len(by_cab) == 1
    assert by_cab[0]["cabinet"] == "Gabinete 1"
    assert by_cab[0]["appointment_count"] == 3
    assert by_cab[0]["completed_count"] == 1
    assert by_cab[0]["total_minutes"] == 60
    assert by_cab[0]["total_hours"] == 1.0
