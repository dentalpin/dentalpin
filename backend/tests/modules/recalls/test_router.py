"""Recalls router smoke tests.

Cover the API surface a receptionist hits while working a call list:
create + duplicate guard, list, log attempt with auto-transition,
snooze, settings GET/PUT, dashboard stats, do_not_contact filter.

Issue #62.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.patients.models import Patient


@pytest.mark.asyncio
async def test_create_then_duplicate_guard_updates_existing(
    client: AsyncClient, auth_headers: dict, test_patient: Patient
):
    payload = {
        "patient_id": str(test_patient.id),
        "due_month": "2026-08-01",
        "reason": "hygiene",
        "priority": "normal",
        "reason_note": "first",
    }
    res = await client.post("/api/v1/recalls/", json=payload, headers=auth_headers)
    assert res.status_code == 201, res.text
    first = res.json()["data"]
    assert first["status"] == "pending"
    assert first["due_month"] == "2026-08-01"

    # Same patient + reason + active status → guard updates instead of insert.
    payload2 = {
        **payload,
        "due_month": "2026-09-01",
        "priority": "high",
        "reason_note": "second",
    }
    res2 = await client.post("/api/v1/recalls/", json=payload2, headers=auth_headers)
    assert res2.status_code == 201, res2.text
    second = res2.json()["data"]
    assert second["id"] == first["id"]  # same row
    assert second["due_month"] == "2026-09-01"
    assert second["priority"] == "high"

    # List shows exactly one row.
    list_res = await client.get(
        f"/api/v1/recalls/?patient_id={test_patient.id}&page_size=10",
        headers=auth_headers,
    )
    assert list_res.status_code == 200
    body = list_res.json()
    assert body["total"] == 1
    assert body["data"][0]["patient"]["first_name"] == "Test"


@pytest.mark.asyncio
async def test_call_queue_keeps_no_answer_and_filters_declined(
    client: AsyncClient, auth_headers: dict, test_patient: Patient
):
    async def create(reason: str) -> str:
        response = await client.post(
            "/api/v1/recalls/",
            headers=auth_headers,
            json={"patient_id": str(test_patient.id), "due_month": "2026-08-01", "reason": reason},
        )
        assert response.status_code == 201
        return response.json()["data"]["id"]

    pending = await create("hygiene")
    unanswered = await create("checkup")
    declined = await create("post_op")
    for recall_id, outcome in (
        (unanswered, "voicemail"),
        (unanswered, "no_answer"),
        (declined, "declined"),
    ):
        result = await client.post(
            f"/api/v1/recalls/{recall_id}/attempts",
            headers=auth_headers,
            json={"channel": "phone", "outcome": outcome},
        )
        assert result.status_code == 201
        if outcome == "no_answer":
            last = result.json()["data"]

    async def fetch(status: str) -> dict:
        response = await client.get(
            "/api/v1/recalls/", headers=auth_headers, params={"status": status}
        )
        assert response.status_code == 200
        return response.json()

    queue = await fetch("to_call")
    assert queue["total"] == 2
    rows = {r["id"]: r for r in queue["data"]}
    assert set(rows) == {pending, unanswered}
    assert rows[pending]["last_attempt"] is None
    assert rows[unanswered]["last_attempt"] == {
        "outcome": "no_answer",
        "attempted_at": last["attempted_at"],
    }
    assert [r["id"] for r in (await fetch("contacted_declined"))["data"]] == [declined]
    assert [r["id"] for r in (await fetch("pending"))["data"]] == [pending]


@pytest.mark.asyncio
async def test_create_recall_for_foreign_patient_rejected(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    db_session: AsyncSession,
):
    """A recall may not be created against a patient in another clinic —
    that would leak the foreign patient's name/phone back through the
    list/export (audit multi-tenancy #1)."""
    from uuid import uuid4

    other_clinic = Clinic(
        id=uuid4(),
        name="Other",
        tax_id="B77777777",
        address={"street": "x", "city": "y"},
        settings={},
    )
    db_session.add(other_clinic)
    foreign_patient = Patient(
        id=uuid4(),
        clinic_id=other_clinic.id,
        first_name="Foreign",
        last_name="Patient",
        phone="+34600000000",
    )
    db_session.add(foreign_patient)
    await db_session.commit()

    res = await client.post(
        "/api/v1/recalls/",
        json={
            "patient_id": str(foreign_patient.id),
            "due_month": "2026-08-01",
            "reason": "hygiene",
        },
        headers=auth_headers,
    )
    assert res.status_code == 404, res.text

    # And the caller's list stays empty — nothing leaked.
    lst = await client.get("/api/v1/recalls/?page_size=10", headers=auth_headers)
    assert lst.json()["total"] == 0


@pytest.mark.asyncio
async def test_create_recall_for_archived_patient_rejected(
    client: AsyncClient,
    auth_headers: dict,
    test_patient: Patient,
    db_session: AsyncSession,
):
    """An archived patient gets no new recall, as the agenda refuses them an
    appointment: the recall would queue a reminder to them (#1526)."""
    from sqlalchemy import func, select

    from app.modules.recalls.models import Recall

    archive = await client.delete(f"/api/v1/patients/{test_patient.id}", headers=auth_headers)
    assert archive.status_code == 204, archive.text

    res = await client.post(
        "/api/v1/recalls/",
        json={
            "patient_id": str(test_patient.id),
            "due_month": "2027-03-01",
            "reason": "hygiene",
        },
        headers=auth_headers,
    )
    assert res.status_code == 404, res.text

    count = await db_session.scalar(
        select(func.count(Recall.id)).where(Recall.patient_id == test_patient.id)
    )
    assert count == 0


@pytest.mark.asyncio
async def test_log_attempt_auto_transitions_status(
    client: AsyncClient, auth_headers: dict, test_patient: Patient
):
    # Seed a recall.
    create = await client.post(
        "/api/v1/recalls/",
        json={
            "patient_id": str(test_patient.id),
            "due_month": "2026-07-01",
            "reason": "checkup",
        },
        headers=auth_headers,
    )
    rid = create.json()["data"]["id"]

    res = await client.post(
        f"/api/v1/recalls/{rid}/attempts",
        json={"channel": "phone", "outcome": "no_answer"},
        headers=auth_headers,
    )
    assert res.status_code == 201, res.text

    detail = (await client.get(f"/api/v1/recalls/{rid}", headers=auth_headers)).json()["data"]
    assert detail["status"] == "contacted_no_answer"
    assert detail["contact_attempt_count"] == 1
    assert len(detail["attempts"]) == 1


@pytest.mark.asyncio
async def test_snooze_bumps_due_month_forward(
    client: AsyncClient, auth_headers: dict, test_patient: Patient
):
    create = await client.post(
        "/api/v1/recalls/",
        json={
            "patient_id": str(test_patient.id),
            "due_month": "2026-06-01",
            "reason": "hygiene",
        },
        headers=auth_headers,
    )
    rid = create.json()["data"]["id"]

    res = await client.post(
        f"/api/v1/recalls/{rid}/snooze",
        json={"months": 4},
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    assert res.json()["data"]["due_month"] == "2026-10-01"


@pytest.mark.asyncio
async def test_settings_lazy_create_and_update(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic
):
    res = await client.get("/api/v1/recalls/settings", headers=auth_headers)
    assert res.status_code == 200
    settings = res.json()["data"]
    assert settings["clinic_id"] == str(test_clinic.id)
    assert settings["reason_intervals"]["hygiene"] == 6
    assert settings["category_to_reason"]["preventivo"] == "hygiene"
    assert settings["auto_suggest_on_treatment_completed"] is True

    update = await client.put(
        "/api/v1/recalls/settings",
        json={
            "reason_intervals": {**settings["reason_intervals"], "hygiene": 4},
            "auto_suggest_on_treatment_completed": False,
        },
        headers=auth_headers,
    )
    assert update.status_code == 200, update.text
    updated = update.json()["data"]
    assert updated["reason_intervals"]["hygiene"] == 4
    assert updated["auto_suggest_on_treatment_completed"] is False


@pytest.mark.asyncio
async def test_overdue_ignores_month_and_matches_the_counter(
    client: AsyncClient, auth_headers: dict, test_patient: Patient, db_session: AsyncSession
):
    from datetime import date

    from app.modules.recalls.models import Recall

    rows = [
        Recall(
            clinic_id=test_patient.clinic_id,
            patient_id=test_patient.id,
            reason="checkup",
            due_month=month,
            status=status,
        )
        for month, status in (
            (date(2020, 1, 1), "pending"),
            (date(2021, 2, 1), "contacted_no_answer"),
            (date(2022, 3, 1), "contacted_declined"),
            (date(2022, 4, 1), "contacted_scheduled"),
            (date(2099, 1, 1), "pending"),
        )
    ]
    db_session.add_all(rows)
    await db_session.commit()
    params = {"month": "2099-01-01", "status": "to_call", "overdue": True}
    response = await client.get("/api/v1/recalls/", headers=auth_headers, params=params)
    assert response.status_code == 200
    body = response.json()
    assert {r["id"] for r in body["data"]} == {str(rows[0].id), str(rows[1].id)}
    stats = await client.get("/api/v1/recalls/stats/dashboard", headers=auth_headers)
    assert body["total"] == stats.json()["data"]["overdue"] == 2
    csv = await client.get("/api/v1/recalls/export.csv", headers=auth_headers, params=params)
    assert csv.status_code == 200
    assert "2020-01-01" in csv.text and "2021-02-01" in csv.text
    assert "2099-01-01" not in csv.text


@pytest.mark.asyncio
async def test_dashboard_stats_endpoint(
    client: AsyncClient, auth_headers: dict, test_patient: Patient
):
    # Seed a recall so the counters are non-zero where relevant.
    await client.post(
        "/api/v1/recalls/",
        json={
            "patient_id": str(test_patient.id),
            "due_month": "1900-01-01",
            "reason": "checkup",
        },
        headers=auth_headers,
    )
    res = await client.get("/api/v1/recalls/stats/dashboard", headers=auth_headers)
    assert res.status_code == 200
    stats = res.json()["data"]
    assert stats["overdue"] >= 1
    assert isinstance(stats["conversion_rate"], float)


@pytest.mark.asyncio
async def test_do_not_contact_excluded_from_active_list(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    test_patient: Patient,
):
    await client.post(
        "/api/v1/recalls/",
        json={
            "patient_id": str(test_patient.id),
            "due_month": "2026-08-01",
            "reason": "hygiene",
        },
        headers=auth_headers,
    )
    test_patient.do_not_contact = True
    await db_session.commit()

    res = await client.get("/api/v1/recalls/?page_size=10", headers=auth_headers)
    assert res.status_code == 200
    assert res.json()["total"] == 0

    # Opting in surfaces the row again.
    res2 = await client.get(
        "/api/v1/recalls/?include_do_not_contact=true&page_size=10",
        headers=auth_headers,
    )
    assert res2.status_code == 200
    assert res2.json()["total"] == 1


@pytest.mark.asyncio
async def test_suggestion_returns_null_when_no_mapping(
    client: AsyncClient, auth_headers: dict, test_patient: Patient
):
    res = await client.get(
        f"/api/v1/recalls/suggestions/next?patient_id={test_patient.id}",
        headers=auth_headers,
    )
    assert res.status_code == 200
    assert res.json()["data"] is None


@pytest.mark.asyncio
async def test_suggestion_uses_category_map(
    client: AsyncClient, auth_headers: dict, test_patient: Patient
):
    res = await client.get(
        f"/api/v1/recalls/suggestions/next?patient_id={test_patient.id}"
        f"&treatment_category_key=preventivo",
        headers=auth_headers,
    )
    assert res.status_code == 200
    suggestion = res.json()["data"]
    assert suggestion is not None
    assert suggestion["reason"] == "hygiene"
    assert suggestion["interval_months"] == 6
    assert suggestion["matched_setting"] is True


@pytest.mark.asyncio
async def test_suggestion_ignores_foreign_patient(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    db_session: AsyncSession,
):
    """A suggestion must never be computed for another clinic's patient,
    even when a matching category mapping exists (audit multi-tenancy)."""
    from uuid import uuid4

    other_clinic = Clinic(
        id=uuid4(),
        name="Other",
        tax_id="B88888888",
        address={"street": "x", "city": "y"},
        settings={},
    )
    db_session.add(other_clinic)
    foreign_patient = Patient(
        id=uuid4(),
        clinic_id=other_clinic.id,
        first_name="Foreign",
        last_name="Patient",
        phone="+34600000001",
    )
    db_session.add(foreign_patient)
    await db_session.commit()

    res = await client.get(
        f"/api/v1/recalls/suggestions/next?patient_id={foreign_patient.id}"
        f"&treatment_category_key=preventivo",
        headers=auth_headers,
    )
    assert res.status_code == 200
    assert res.json()["data"] is None
