"""``GET /budget/budgets?search=`` finds a patient by full name (#1372).

The search matched ``first_name || ' ' || last_name`` as one string, so
"Daniel García" worked but the reversed "García Daniel" (the usual order
on Spanish lists) found nothing. Now every whitespace-separated term must
match the budget number or the patient's first or last name.
"""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.patients.models import Patient

B = "/api/v1/budget/budgets"


async def _draft(client: AsyncClient, h: dict, patient_id: str) -> str:
    r = await client.post(B, json={"patient_id": patient_id, "valid_from": "2024-01-01"}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["data"]["budget_number"]


async def _numbers(client: AsyncClient, h: dict, search: str) -> list[str]:
    r = await client.get(B, params={"search": search}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == len(body["data"])
    return sorted(b["budget_number"] for b in body["data"])


@pytest.mark.asyncio
async def test_budget_search_matches_full_name_in_either_order(
    client: AsyncClient,
    auth_headers: dict,
    budget_clinic_setup: dict,
    db_session: AsyncSession,
) -> None:
    daniel = Patient(
        id=uuid4(),
        clinic_id=UUID(budget_clinic_setup["clinic_id"]),
        first_name="Daniel",
        last_name="García López",
    )
    db_session.add(daniel)
    await db_session.commit()

    daniel_no = await _draft(client, auth_headers, str(daniel.id))
    other_no = await _draft(client, auth_headers, budget_clinic_setup["patient_id"])

    assert await _numbers(client, auth_headers, "Daniel García") == [daniel_no]
    assert await _numbers(client, auth_headers, "García Daniel") == [daniel_no]
    # Partial double surname, mixed case.
    assert await _numbers(client, auth_headers, "daniel lóp") == [daniel_no]
    assert await _numbers(client, auth_headers, "Daniel Patient") == []
    # A single term still matches the budget number.
    assert await _numbers(client, auth_headers, other_no) == [other_no]
