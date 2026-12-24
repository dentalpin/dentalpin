"""Warnings built from the medical history need the medical-history permission."""

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import ClinicMembership


@pytest.mark.asyncio
@pytest.mark.parametrize(("role", "expected"), [("receptionist", 403), ("assistant", 200)])
async def test_warnings_follow_medical_history_access(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    test_patient,
    role: str,
    expected: int,
):
    pid = test_patient.id
    await db_session.execute(update(ClinicMembership).values(role=role))
    await db_session.commit()

    for path in (
        f"medical_reference/patients/{pid}/flags",
        f"prescriptions/patients/{pid}/prescribe-warnings",
    ):
        res = await client.get(f"/api/v1/{path}", headers=auth_headers)
        assert res.status_code == expected, (path, res.text)

    # Prescriptions themselves stay readable for both roles.
    res = await client.get(
        f"/api/v1/prescriptions/patients/{pid}/prescriptions", headers=auth_headers
    )
    assert res.status_code == 200, res.text
