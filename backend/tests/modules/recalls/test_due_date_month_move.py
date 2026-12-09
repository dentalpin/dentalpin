"""Moving a recall month keeps its exact due day in that month (#1430)."""

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.patients.models import Patient
from app.modules.recalls.models import Recall
from app.modules.recalls.service import RecallService


@pytest.mark.asyncio
async def test_snooze_moves_exact_day_and_dashboard_week(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> None:
    recall = Recall(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        due_month=date(2026, 12, 1),
        due_date=date(2026, 12, 4),
        reason="checkup",
        status="pending",
    )
    db_session.add(recall)
    await db_session.flush()

    before = await RecallService.dashboard_stats(
        db_session, test_clinic.id, today=date(2026, 12, 4)
    )
    assert before["due_this_week"] == 1

    await RecallService.snooze(db_session, test_clinic.id, recall.id, 3, None, None)

    assert recall.due_month == date(2027, 3, 1)
    assert recall.due_date == date(2027, 3, 4)
    after = await RecallService.dashboard_stats(db_session, test_clinic.id, today=date(2026, 12, 4))
    assert after["due_this_week"] == 0
    assert after["due_this_month"] == 0


@pytest.mark.asyncio
async def test_patch_clamps_exact_day_and_respects_explicit_date(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
) -> None:
    recall = Recall(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        due_month=date(2027, 1, 1),
        due_date=date(2027, 1, 31),
        reason="hygiene",
        status="pending",
    )
    db_session.add(recall)
    await db_session.flush()

    await RecallService.update(
        db_session, test_clinic.id, recall.id, {"due_month": date(2027, 2, 1)}
    )
    assert recall.due_date == date(2027, 2, 28)

    await RecallService.update(
        db_session,
        test_clinic.id,
        recall.id,
        {"due_month": date(2027, 3, 1), "due_date": date(2027, 3, 16)},
    )
    assert recall.due_date == date(2027, 3, 16)

    await RecallService.update(
        db_session, test_clinic.id, recall.id, {"due_month": date(2027, 4, 1), "due_date": None}
    )
    assert recall.due_date is None
