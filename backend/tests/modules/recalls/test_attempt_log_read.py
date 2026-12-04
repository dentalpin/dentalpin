"""The call list reads a recall's logged attempts back (#1427).

``GET /recalls/{id}/attempts`` is what the call-list row loads when the
receptionist opens it. It must carry who logged each attempt as a name
(not just a user id, which the receptionist can't resolve: ``/users``
needs admin rights), and the receptionist's role must be allowed to read it.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.modules.patients.models import Patient


async def _recall_with_attempt(
    client: AsyncClient, headers: dict, patient: Patient
) -> tuple[str, dict]:
    create = await client.post(
        "/api/v1/recalls/",
        json={"patient_id": str(patient.id), "due_month": "2026-12-01", "reason": "hygiene"},
        headers=headers,
    )
    assert create.status_code == 201, create.text
    rid = create.json()["data"]["id"]
    res = await client.post(
        f"/api/v1/recalls/{rid}/attempts",
        json={"channel": "phone", "outcome": "no_answer", "note": "Call back after 18:00"},
        headers=headers,
    )
    assert res.status_code == 201, res.text
    return rid, res.json()["data"]


@pytest.mark.asyncio
async def test_attempts_list_carries_the_actor_name(
    client: AsyncClient, auth_headers: dict, test_patient: Patient
):
    rid, logged = await _recall_with_attempt(client, auth_headers, test_patient)

    res = await client.get(f"/api/v1/recalls/{rid}/attempts", headers=auth_headers)
    assert res.status_code == 200, res.text
    [attempt] = res.json()["data"]
    assert attempt["channel"] == "phone"
    assert attempt["outcome"] == "no_answer"
    assert attempt["note"] == "Call back after 18:00"
    assert attempt["attempted_at"]
    assert attempt.get("attempted_by_name") == "Test User"

    # The detail payload uses the same attempt shape.
    detail = (await client.get(f"/api/v1/recalls/{rid}", headers=auth_headers)).json()["data"]
    assert detail["attempts"][0]["attempted_by_name"] == "Test User"
    # And so does the POST answer.
    assert logged["attempted_by_name"] == "Test User"


@pytest.mark.asyncio
async def test_receptionist_can_read_the_attempts(
    client: AsyncClient,
    auth_headers: dict,
    test_patient: Patient,
    test_clinic: Clinic,
    db_session: AsyncSession,
):
    rid, _ = await _recall_with_attempt(client, auth_headers, test_patient)
    await db_session.execute(
        update(ClinicMembership)
        .where(ClinicMembership.clinic_id == test_clinic.id)
        .values(role="receptionist")
    )
    await db_session.commit()

    res = await client.get(f"/api/v1/recalls/{rid}/attempts", headers=auth_headers)
    assert res.status_code == 200, res.text
    assert len(res.json()["data"]) == 1
