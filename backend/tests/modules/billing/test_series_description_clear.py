"""``PUT /series/{id}``: an explicit null clears the description (#1492).

The edit screen used to drop an emptied description from the body, and
the endpoint reads a missing key as "unchanged", so the old text stayed.
The screen now sends ``description: null``; this pins the API side of
that contract: null clears, a missing key keeps.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.core.auth.models import Clinic


async def _create(client: AsyncClient, headers: dict) -> dict:
    created = await client.post(
        "/api/v1/billing/series",
        json={"prefix": "DSC", "series_type": "invoice", "description": "Serie 2025"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return created.json()["data"]


@pytest.mark.asyncio
async def test_null_description_clears_it(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic
):
    series = await _create(client, auth_headers)
    updated = await client.put(
        f"/api/v1/billing/series/{series['id']}",
        json={"prefix": "DSC", "description": None},
        headers=auth_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["description"] is None


@pytest.mark.asyncio
async def test_missing_description_keeps_it(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic
):
    series = await _create(client, auth_headers)
    updated = await client.put(
        f"/api/v1/billing/series/{series['id']}",
        json={"prefix": "DSC", "is_active": True},
        headers=auth_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["description"] == "Serie 2025"
