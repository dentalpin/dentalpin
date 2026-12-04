"""API tests for professional-hours endpoints."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.core.auth.models import User


@pytest.mark.asyncio
async def test_get_professional_hours(
    client: AsyncClient, auth_headers: dict, test_clinic, dentist_user: User
):
    res = await client.get(
        f"/api/v1/schedules/professionals/{dentist_user.id}/hours",
        headers=auth_headers,
    )
    assert res.status_code == 200
    assert res.json()["data"]["user_id"] == str(dentist_user.id)


@pytest.mark.asyncio
async def test_get_professional_hours_rejects_non_professional(
    client: AsyncClient, auth_headers: dict, test_clinic, receptionist_user: User
):
    res = await client.get(
        f"/api/v1/schedules/professionals/{receptionist_user.id}/hours",
        headers=auth_headers,
    )
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_update_professional_hours(
    client: AsyncClient, auth_headers: dict, test_clinic, dentist_user: User
):
    payload = {
        "days": [
            {
                "weekday": 1,
                "shifts": [{"start_time": "10:00:00", "end_time": "12:00:00"}],
            }
        ]
    }
    res = await client.put(
        f"/api/v1/schedules/professionals/{dentist_user.id}/hours",
        json=payload,
        headers=auth_headers,
    )
    assert res.status_code == 200
    tuesday = next(d for d in res.json()["data"]["days"] if d["weekday"] == 1)
    assert len(tuesday["shifts"]) == 1


@pytest.mark.asyncio
async def test_professional_override_lifecycle(
    client: AsyncClient, auth_headers: dict, test_clinic, dentist_user: User
):
    create_res = await client.post(
        f"/api/v1/schedules/professionals/{dentist_user.id}/overrides",
        json={
            "start_date": "2026-08-01",
            "end_date": "2026-08-15",
            "kind": "unavailable",
            "reason": "Vacaciones verano",
            "shifts": [],
        },
        headers=auth_headers,
    )
    assert create_res.status_code == 201
    override_id = create_res.json()["data"]["id"]

    del_res = await client.delete(
        f"/api/v1/schedules/professionals/{dentist_user.id}/overrides/{override_id}",
        headers=auth_headers,
    )
    assert del_res.status_code == 204


def _states(res) -> list[tuple[str, str, str]]:
    return [(r["start"][11:16], r["end"][11:16], r["state"]) for r in res.json()["data"]["ranges"]]


@pytest.mark.asyncio
async def test_get_professional_hours_does_not_turn_professional_off(
    client: AsyncClient, auth_headers: dict, test_clinic, dentist_user: User
):
    """Reading a professional's hours must not change their availability (#1395).

    A professional without a weekly row inherits the clinic's hours; the
    GET used to insert an empty row, after which every day resolved to
    ``professional_off``.
    """
    res = await client.put(
        "/api/v1/schedules/clinic-hours",
        json={
            "days": [
                {"weekday": 0, "shifts": [{"start_time": "09:00", "end_time": "18:00"}]},
            ]
        },
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text

    # 2026-12-07 is a Monday.
    params = {
        "start": "2026-12-07",
        "end": "2026-12-07",
        "professional_id": str(dentist_user.id),
    }
    before = await client.get("/api/v1/schedules/availability", params=params, headers=auth_headers)
    assert ("09:00", "18:00", "open") in _states(before)

    res = await client.get(
        f"/api/v1/schedules/professionals/{dentist_user.id}/hours",
        headers=auth_headers,
    )
    assert res.status_code == 200

    after = await client.get("/api/v1/schedules/availability", params=params, headers=auth_headers)
    assert _states(after) == _states(before)

    data = res.json()["data"]
    assert data["id"] is None
    assert [d["weekday"] for d in data["days"]] == list(range(7))
    # The editor shows the hours the professional actually follows.
    clinic = await client.get("/api/v1/schedules/clinic-hours", headers=auth_headers)
    assert data["days"] == clinic.json()["data"]["days"]

    # Saving an empty template (or a row left by the old GET) keeps inheriting.
    res = await client.put(
        f"/api/v1/schedules/professionals/{dentist_user.id}/hours",
        json={"days": [{"weekday": wd, "shifts": []} for wd in range(7)]},
        headers=auth_headers,
    )
    assert res.json()["data"]["id"] is None
    after = await client.get("/api/v1/schedules/availability", params=params, headers=auth_headers)
    assert _states(after) == _states(before)


@pytest.mark.asyncio
async def test_saving_professional_hours_after_get_creates_the_row(
    client: AsyncClient, auth_headers: dict, test_clinic, dentist_user: User
):
    """The editor still works for a professional without a row: GET, then PUT."""
    url = f"/api/v1/schedules/professionals/{dentist_user.id}/hours"
    assert (await client.get(url, headers=auth_headers)).json()["data"]["id"] is None

    days = [{"weekday": wd, "shifts": []} for wd in range(7)]
    days[2]["shifts"] = [{"start_time": "10:00", "end_time": "14:00"}]
    res = await client.put(url, json={"days": days}, headers=auth_headers)
    assert res.status_code == 200, res.text
    saved = res.json()["data"]
    assert saved["id"] is not None

    reread = (await client.get(url, headers=auth_headers)).json()["data"]
    assert reread["id"] == saved["id"]
    wednesday = next(d for d in reread["days"] if d["weekday"] == 2)
    assert [(s["start_time"], s["end_time"]) for s in wednesday["shifts"]] == [
        ("10:00:00", "14:00:00")
    ]
