"""PATCH can't move a recall onto a reason the patient already has an
active recall for (#1453).

``POST /recalls/`` folds a second recall for the same (patient, reason)
into the active one. ``PATCH`` changing ``reason`` skipped that guard and
left two active recalls for the same patient and reason on the call list.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.modules.patients.models import Patient


async def _new_recall(client: AsyncClient, headers: dict, patient: Patient, reason: str) -> str:
    res = await client.post(
        "/api/v1/recalls/",
        json={
            "patient_id": str(patient.id),
            "due_month": "2026-08-01",
            "reason": reason,
            "priority": "normal",
        },
        headers=headers,
    )
    assert res.status_code == 201, res.text
    return res.json()["data"]["id"]


async def _active_reasons(client: AsyncClient, headers: dict, patient: Patient) -> list[str]:
    res = await client.get(f"/api/v1/recalls/patients/{patient.id}", headers=headers)
    assert res.status_code == 200, res.text
    return sorted(
        r["reason"]
        for r in res.json()["data"]
        if r["status"] in ("pending", "contacted_no_answer", "contacted_scheduled")
    )


@pytest.mark.asyncio
async def test_patch_reason_onto_existing_active_recall_is_409(
    client: AsyncClient, auth_headers: dict, test_patient: Patient
):
    hygiene_id = await _new_recall(client, auth_headers, test_patient, "hygiene")
    checkup_id = await _new_recall(client, auth_headers, test_patient, "checkup")

    res = await client.patch(
        f"/api/v1/recalls/{checkup_id}", json={"reason": "hygiene"}, headers=auth_headers
    )

    assert res.status_code == 409, res.text
    assert hygiene_id in res.json()["message"]
    assert await _active_reasons(client, auth_headers, test_patient) == ["checkup", "hygiene"]


@pytest.mark.asyncio
async def test_patch_reason_to_free_reason_or_same_reason_still_works(
    client: AsyncClient, auth_headers: dict, test_patient: Patient
):
    await _new_recall(client, auth_headers, test_patient, "hygiene")
    checkup_id = await _new_recall(client, auth_headers, test_patient, "checkup")
    url = f"/api/v1/recalls/{checkup_id}"

    same = await client.patch(
        url, json={"reason": "checkup", "priority": "high"}, headers=auth_headers
    )
    assert same.status_code == 200, same.text
    moved = await client.patch(url, json={"reason": "ortho_review"}, headers=auth_headers)
    assert moved.status_code == 200, moved.text
    assert moved.json()["data"]["reason"] == "ortho_review"


@pytest.mark.asyncio
async def test_patch_reason_onto_closed_recall_reason_is_allowed(
    client: AsyncClient, auth_headers: dict, test_patient: Patient
):
    hygiene_id = await _new_recall(client, auth_headers, test_patient, "hygiene")
    done = await client.post(f"/api/v1/recalls/{hygiene_id}/done", headers=auth_headers)
    assert done.status_code == 200, done.text
    checkup_id = await _new_recall(client, auth_headers, test_patient, "checkup")

    res = await client.patch(
        f"/api/v1/recalls/{checkup_id}", json={"reason": "hygiene"}, headers=auth_headers
    )

    assert res.status_code == 200, res.text
