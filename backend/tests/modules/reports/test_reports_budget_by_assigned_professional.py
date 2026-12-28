"""Budgets report "By professional" groups on the assigned professional (#1944).

It grouped on ``Budget.created_by``, so quotes typed up by reception or an
admin all landed under that person, while the budget list's professional
filter and the user manual use ``assigned_professional_id``.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.modules.patients.models import Patient


async def _dentist(db: AsyncSession, clinic: Clinic) -> User:
    dentist = User(
        email=f"bap-{uuid4().hex[:8]}@test.clinic",
        password_hash="not-a-real-hash",
        first_name="Dana",
        last_name="Dentist",
    )
    db.add(dentist)
    await db.flush()
    db.add(ClinicMembership(user_id=dentist.id, clinic_id=clinic.id, role="dentist"))
    await db.commit()
    return dentist


@pytest.mark.asyncio
async def test_by_professional_follows_assigned_professional_like_the_list(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
):
    dentist = await _dentist(db_session, test_clinic)

    # The logged-in admin types up both quotes; only one names a professional.
    assigned = await client.post(
        "/api/v1/budget/budgets",
        headers=auth_headers,
        json={
            "patient_id": str(test_patient.id),
            "assigned_professional_id": str(dentist.id),
            "items": [],
        },
    )
    assert assigned.status_code == 201, assigned.text
    unassigned = await client.post(
        "/api/v1/budget/budgets",
        headers=auth_headers,
        json={"patient_id": str(test_patient.id), "items": []},
    )
    assert unassigned.status_code == 201, unassigned.text
    today = assigned.json()["data"]["valid_from"]
    period = {"date_from": today, "date_to": today}

    listed = await client.get(
        "/api/v1/budget/budgets",
        headers=auth_headers,
        params={"assigned_professional_id": str(dentist.id), **period},
    )
    assert listed.json()["total"] == 1

    report = await client.get(
        "/api/v1/reports/budgets/by-professional", headers=auth_headers, params=period
    )
    assert report.status_code == 200, report.text
    rows = {
        (row["professional_id"], row["professional_name"]): row["budget_count"]
        for row in report.json()["data"]
    }
    assert rows == {(str(dentist.id), "Dana Dentist"): 1, (None, None): 1}
