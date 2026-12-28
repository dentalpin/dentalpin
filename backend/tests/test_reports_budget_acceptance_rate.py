"""Per-professional quote acceptance rate uses the clinic card's formula (#1314).

The summary card is accepted / (accepted + rejected); the per-professional
rows used to divide by every quote created, drafts included, so one
professional's row disagreed with the clinic card on the same page.
"""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User
from app.core.utils.dates import clinic_today_for
from app.modules.budget.models import Budget
from app.modules.patients.models import Patient
from app.modules.reports.services import BudgetReportService


async def _user(db: AsyncSession, first_name: str) -> User:
    user = User(
        email=f"rar-{uuid4().hex[:8]}@test.clinic",
        password_hash="not-a-real-hash",
        first_name=first_name,
        last_name="Pro",
    )
    db.add(user)
    await db.commit()
    return user


async def _budgets(db, clinic_id, patient_id, professional_id, statuses: list[str]) -> None:
    # Rows are grouped by the assigned professional (#1944); the creator is
    # the same user here, which this file does not depend on.
    for status in statuses:
        db.add(
            Budget(
                clinic_id=clinic_id,
                patient_id=patient_id,
                budget_number=f"PRES-{uuid4().hex[:8]}",
                status=status,
                valid_from=date(2024, 1, 1),
                created_by=professional_id,
                assigned_professional_id=professional_id,
            )
        )
    await db.commit()


@pytest.mark.asyncio
async def test_by_professional_rate_matches_clinic_formula(
    db_session: AsyncSession, test_clinic: Clinic
):
    clinic_id = test_clinic.id
    patient = Patient(clinic_id=clinic_id, first_name="Rate", last_name="Patient")
    db_session.add(patient)
    await db_session.commit()

    ana = await _user(db_session, "Ana")
    ben = await _user(db_session, "Ben")
    # Ana: 1 accepted, 1 rejected, 2 drafts, plus statuses the clinic card does
    # not count as decided (completed, expired, cancelled).
    await _budgets(
        db_session,
        clinic_id,
        patient.id,
        ana.id,
        ["accepted", "rejected", "draft", "draft", "completed", "expired", "cancelled"],
    )
    # Ben: nothing decided yet -> 0.0, same as the clinic card's empty case.
    await _budgets(db_session, clinic_id, patient.id, ben.id, ["draft", "expired"])

    today = await clinic_today_for(db_session, clinic_id)
    rows = await BudgetReportService.get_by_professional(db_session, clinic_id, today, today)
    by_id = {row["professional_id"]: row for row in rows}

    assert by_id[ana.id]["budget_count"] == 7
    assert by_id[ana.id]["accepted_count"] == 1
    assert by_id[ana.id]["acceptance_rate"] == 50.0
    assert by_id[ben.id]["acceptance_rate"] == 0.0


@pytest.mark.asyncio
async def test_single_professional_row_equals_clinic_card(
    db_session: AsyncSession, test_clinic: Clinic
):
    clinic_id = test_clinic.id
    patient = Patient(clinic_id=clinic_id, first_name="Rate", last_name="Patient")
    db_session.add(patient)
    await db_session.commit()

    solo = await _user(db_session, "Solo")
    await _budgets(
        db_session,
        clinic_id,
        patient.id,
        solo.id,
        ["accepted", "accepted", "rejected", "draft", "completed"],
    )

    today = await clinic_today_for(db_session, clinic_id)
    summary = await BudgetReportService.get_summary(db_session, clinic_id, today, today)
    rows = await BudgetReportService.get_by_professional(db_session, clinic_id, today, today)

    assert len(rows) == 1
    assert rows[0]["acceptance_rate"] == summary["acceptance_rate"] == 66.7
