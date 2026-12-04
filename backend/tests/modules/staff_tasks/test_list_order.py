"""staff_tasks: list order puts open and claimed work ahead of finished work (#1364).

Only ``done`` stamps ``completed_at``, so sorting on that column left
cancelled tasks among the open work, by due date. A cancelled task due
last week then led the board ahead of claimed and open tasks.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient

from app.core.auth.models import Clinic


async def _titles(client: AsyncClient, headers: dict) -> list[tuple[str, str]]:
    r = await client.get(
        "/api/v1/staff_tasks/", params={"page": 1, "page_size": 20}, headers=headers
    )
    assert r.status_code == 200, r.text
    return [(t["status"], t["title"]) for t in r.json()["data"]]


@pytest.mark.asyncio
async def test_cancelled_tasks_sort_with_finished_work(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic
):
    today = date.today()
    made: dict[str, str] = {}
    for title, due in (
        ("open no due", None),
        ("open due +3", today + timedelta(days=3)),
        ("cancelled due -5", today - timedelta(days=5)),
        ("claimed due +1", today + timedelta(days=1)),
        ("done due -9", today - timedelta(days=9)),
    ):
        body: dict = {"title": title}
        if due:
            body["due_date"] = due.isoformat()
        r = await client.post("/api/v1/staff_tasks/", json=body, headers=auth_headers)
        assert r.status_code == 201, r.text
        made[title] = r.json()["data"]["id"]
    for title, new_status in (
        ("cancelled due -5", "cancelled"),
        ("claimed due +1", "claimed"),
        ("done due -9", "done"),
    ):
        r = await client.patch(
            f"/api/v1/staff_tasks/{made[title]}", json={"status": new_status}, headers=auth_headers
        )
        assert r.status_code == 200, r.text

    assert await _titles(client, auth_headers) == [
        ("claimed", "claimed due +1"),
        ("open", "open due +3"),
        ("open", "open no due"),
        ("done", "done due -9"),
        ("cancelled", "cancelled due -5"),
    ]

    # Reopening a cancelled task brings it back among the open work.
    r = await client.patch(
        f"/api/v1/staff_tasks/{made['cancelled due -5']}",
        json={"status": "open"},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    assert (await _titles(client, auth_headers))[0] == ("open", "cancelled due -5")
