"""Clinic settings for the unified odontogram."""

from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership

PATH = "/api/v1/treatment_plan/settings"
KEY = "unified_odontogram_enabled"


async def add_demo_clinic(
    db: AsyncSession, member_of: Clinic, role: str, settings: dict | None = None
) -> Clinic:
    user_id = await db.scalar(
        select(ClinicMembership.user_id).where(ClinicMembership.clinic_id == member_of.id)
    )
    clinic = Clinic(id=uuid4(), name="Clínica Demo", tax_id="DEMO-BV", settings=settings or {})
    db.add(clinic)
    await db.flush()
    db.add(ClinicMembership(id=uuid4(), user_id=user_id, clinic_id=clinic.id, role=role))
    await db.commit()
    return clinic


@pytest.mark.asyncio
async def test_settings_default_disabled(
    client: AsyncClient, auth_headers: dict[str, str], test_clinic: Clinic
) -> None:
    result = await client.get(PATH, headers=auth_headers, params={"clinic_id": test_clinic.id})
    assert result.status_code == 200
    assert result.json()["data"] == {KEY: False}


@pytest.mark.asyncio
async def test_settings_persist_without_overwriting_other_keys_or_clinics(
    client: AsyncClient,
    auth_headers: dict[str, str],
    test_clinic: Clinic,
    db_session: AsyncSession,
) -> None:
    other = await add_demo_clinic(db_session, test_clinic, "admin")
    primary_id, other_id = test_clinic.id, other.id
    for enabled in (True, False):
        result = await client.put(
            PATH, headers=auth_headers, params={"clinic_id": primary_id}, json={KEY: enabled}
        )
        assert result.status_code == 200, result.text
        assert result.json()["data"] == {KEY: enabled}
        db_session.expire_all()

        reread = await client.get(PATH, headers=auth_headers, params={"clinic_id": primary_id})
        assert reread.status_code == 200
        assert reread.json()["data"] == {KEY: enabled}
        primary = await db_session.get(Clinic, primary_id)
        assert primary.settings == {"slot_duration_min": 15, KEY: enabled}

        isolated = await client.get(PATH, headers=auth_headers, params={"clinic_id": other_id})
        assert isolated.status_code == 200
        assert isolated.json()["data"] == {KEY: False}


@pytest.mark.asyncio
async def test_settings_permissions(
    client: AsyncClient,
    auth_headers: dict[str, str],
    test_clinic: Clinic,
    db_session: AsyncSession,
) -> None:
    assistant = await add_demo_clinic(db_session, test_clinic, "assistant", {KEY: True})
    params = {"clinic_id": assistant.id}
    result = await client.get(PATH, headers=auth_headers, params=params)
    assert result.status_code == 200
    assert result.json()["data"] == {KEY: True}
    denied = await client.put(PATH, headers=auth_headers, params=params, json={KEY: False})
    assert denied.status_code == 403
    result = await client.get(PATH, headers=auth_headers, params=params)
    assert result.json()["data"] == {KEY: True}

    # Membership in a different clinic does not grant access to this UUID.
    for method in ("GET", "PUT"):
        response = await client.request(
            method,
            PATH,
            headers=auth_headers,
            params={"clinic_id": uuid4()},
            **({"json": {KEY: True}} if method == "PUT" else {}),
        )
        assert response.status_code == 403
