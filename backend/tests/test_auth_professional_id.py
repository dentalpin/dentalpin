"""Colegiado number (``users.professional_id``) can be set from the users API.

The column existed and fed the consent templates, but neither the create nor
the update schema accepted it, so the number could not be filled in.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User

NEW_USER = {
    "email": "colegiada@test.clinic",
    "password": "Str0ngPassw0rd!!",
    "first_name": "Col",
    "last_name": "Egiada",
    "role": "dentist",
}


async def _create(client: AsyncClient, headers: dict[str, str], **extra: object) -> dict:
    response = await client.post("/api/v1/auth/users", json={**NEW_USER, **extra}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def _listed(client: AsyncClient, headers: dict[str, str], user_id: str) -> dict:
    response = await client.get("/api/v1/auth/users", headers=headers)
    assert response.status_code == 200, response.text
    return next(u for u in response.json()["data"] if u["id"] == user_id)


@pytest.mark.asyncio
async def test_create_user_with_professional_id(
    client: AsyncClient, auth_headers: dict[str, str], test_clinic: Clinic
) -> None:
    created = await _create(client, auth_headers, professional_id="  28/12345  ")
    assert created["professional_id"] == "28/12345"
    assert (await _listed(client, auth_headers, created["id"]))["professional_id"] == "28/12345"


@pytest.mark.asyncio
async def test_create_user_without_professional_id_is_none(
    client: AsyncClient, auth_headers: dict[str, str], test_clinic: Clinic
) -> None:
    created = await _create(client, auth_headers)
    assert created["professional_id"] is None


@pytest.mark.asyncio
async def test_update_sets_keeps_and_clears_professional_id(
    client: AsyncClient,
    auth_headers: dict[str, str],
    test_clinic: Clinic,
    db_session: AsyncSession,
) -> None:
    created = await _create(client, auth_headers)
    url = f"/api/v1/auth/users/{created['id']}"

    set_ = await client.put(url, json={"professional_id": "28/12345"}, headers=auth_headers)
    assert set_.status_code == 200, set_.text
    assert set_.json()["data"]["professional_id"] == "28/12345"

    # A request that does not mention the field keeps it.
    renamed = await client.put(url, json={"first_name": "Otra"}, headers=auth_headers)
    assert renamed.json()["data"]["professional_id"] == "28/12345"

    # Empty string and null both clear it.
    for blank in ("", "   ", None):
        again = await client.put(url, json={"professional_id": "28/99"}, headers=auth_headers)
        assert again.json()["data"]["professional_id"] == "28/99"
        cleared = await client.put(url, json={"professional_id": blank}, headers=auth_headers)
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["data"]["professional_id"] is None
        user = await db_session.scalar(select(User).where(User.email == NEW_USER["email"]))
        assert user is not None
        await db_session.refresh(user)
        assert user.professional_id is None


@pytest.mark.asyncio
async def test_professional_id_too_long_is_rejected(
    client: AsyncClient, auth_headers: dict[str, str], test_clinic: Clinic
) -> None:
    created = await _create(client, auth_headers)
    response = await client.put(
        f"/api/v1/auth/users/{created['id']}",
        json={"professional_id": "9" * 51},
        headers=auth_headers,
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_update_professional_id_needs_user_write_permission(
    client: AsyncClient, auth_headers: dict[str, str], test_clinic: Clinic
) -> None:
    created = await _create(client, auth_headers)
    response = await client.put(
        f"/api/v1/auth/users/{created['id']}", json={"professional_id": "1"}
    )
    assert response.status_code in (401, 403)
