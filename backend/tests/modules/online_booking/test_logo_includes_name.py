"""Tests for the online_booking ``logo_includes_name`` registry setting (#1959)."""

from __future__ import annotations

import base64
import io
from uuid import uuid4

import pytest
from booking_helpers import configure, professional
from httpx import AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.service import create_access_token, hash_password


def _synthetic_logo_base64() -> str:
    image = Image.new("RGBA", (240, 60), (18, 127, 131, 255))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


async def _upload_logo(client: AsyncClient, headers: dict) -> None:
    response = await client.put(
        "/api/v1/online_booking/settings/logo",
        headers=headers,
        json={"filename": "clinic-logo.png", "data": _synthetic_logo_base64()},
    )
    assert response.status_code == 200, response.text


async def _user_headers(db: AsyncSession, clinic_id, role: str) -> dict[str, str]:
    user = User(
        id=uuid4(),
        email=f"{role}-{uuid4()}@example.invalid",
        password_hash=hash_password("Synthetic123!"),
        first_name="Synthetic",
        last_name=role.title(),
        is_active=True,
    )
    db.add(user)
    await db.flush()
    db.add(
        ClinicMembership(
            id=uuid4(),
            user_id=user.id,
            clinic_id=clinic_id,
            role=role,
            is_professional=role == "dentist",
        )
    )
    await db.commit()
    token = create_access_token(user_id=user.id, clinic_id=clinic_id)
    return {
        "Authorization": f"Bearer {token}",
        "X-Clinic-ID": str(clinic_id),
    }


@pytest.mark.asyncio
async def test_logo_includes_name_default_off_and_toggle_on(
    client: AsyncClient, db_session: AsyncSession, auth_headers: dict, test_clinic: Clinic
) -> None:
    prof = await professional(db_session, test_clinic.id)
    await configure(db_session, test_clinic.id, prof.id)
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}
    await _upload_logo(client, headers)

    declared = await client.get("/api/v1/settings/online_booking", headers=headers)
    assert declared.status_code == 200, declared.text
    payload = declared.json()["data"]
    assert payload["module"] == "online_booking"
    assert [spec["key"] for spec in payload["settings"]] == ["logo_includes_name"]
    assert payload["settings"][0]["type"] == "boolean"
    assert payload["settings"][0]["default"] is False
    assert payload["settings"][0]["writable"] is True
    assert payload["values"] == {"logo_includes_name": False}

    public_default = await client.get(f"/api/v1/online_booking/public/{test_clinic.id}/config")
    assert public_default.status_code == 200
    branding = public_default.json()["data"]["branding"]
    assert branding["logo_url"] == f"/api/v1/online_booking/public/{test_clinic.id}/logo"
    assert branding["logo_includes_name"] is False

    enabled = await client.patch(
        "/api/v1/settings/online_booking",
        headers=headers,
        json={"values": {"logo_includes_name": True}},
    )
    assert enabled.status_code == 200, enabled.text
    assert enabled.json()["data"]["values"] == {"logo_includes_name": True}

    public_on = await client.get(f"/api/v1/online_booking/public/{test_clinic.id}/config")
    assert public_on.status_code == 200
    assert public_on.json()["data"]["branding"]["logo_includes_name"] is True

    invalid = await client.patch(
        "/api/v1/settings/online_booking",
        headers=headers,
        json={"values": {"logo_includes_name": "yes"}},
    )
    assert invalid.status_code == 422


@pytest.mark.asyncio
async def test_logo_includes_name_is_false_without_logo(
    client: AsyncClient, db_session: AsyncSession, auth_headers: dict, test_clinic: Clinic
) -> None:
    prof = await professional(db_session, test_clinic.id)
    await configure(db_session, test_clinic.id, prof.id)
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}

    patched = await client.patch(
        "/api/v1/settings/online_booking",
        headers=headers,
        json={"values": {"logo_includes_name": True}},
    )
    assert patched.status_code == 200

    public_no_logo = await client.get(f"/api/v1/online_booking/public/{test_clinic.id}/config")
    assert public_no_logo.status_code == 200
    branding = public_no_logo.json()["data"]["branding"]
    assert branding["logo_url"] is None
    assert branding["logo_includes_name"] is False

    await _upload_logo(client, headers)
    public_with_logo = await client.get(f"/api/v1/online_booking/public/{test_clinic.id}/config")
    assert public_with_logo.json()["data"]["branding"]["logo_includes_name"] is True

    deleted = await client.delete("/api/v1/online_booking/settings/logo", headers=headers)
    assert deleted.status_code == 200
    public_after_delete = await client.get(f"/api/v1/online_booking/public/{test_clinic.id}/config")
    assert public_after_delete.json()["data"]["branding"]["logo_url"] is None
    assert public_after_delete.json()["data"]["branding"]["logo_includes_name"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["receptionist", "dentist"])
async def test_logo_includes_name_requires_online_booking_settings_permission(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic, role: str
) -> None:
    headers = await _user_headers(db_session, test_clinic.id, role)

    read_resp = await client.get("/api/v1/settings/online_booking", headers=headers)
    assert read_resp.status_code == 200
    assert read_resp.json()["data"]["settings"] == []
    assert read_resp.json()["data"]["values"] == {}

    write_resp = await client.patch(
        "/api/v1/settings/online_booking",
        headers=headers,
        json={"values": {"logo_includes_name": True}},
    )
    assert write_resp.status_code == 403

    unauth = await client.get("/api/v1/settings/online_booking")
    assert unauth.status_code == 401


@pytest.mark.asyncio
async def test_logo_includes_name_is_clinic_isolated(
    client: AsyncClient, db_session: AsyncSession, auth_headers: dict, test_clinic: Clinic
) -> None:
    other_clinic = Clinic(
        id=uuid4(),
        name="Other Synthetic Clinic",
        tax_id="B87654321",
        address={},
        settings={},
    )
    db_session.add(other_clinic)
    await db_session.commit()

    prof_a = await professional(db_session, test_clinic.id)
    prof_b = await professional(db_session, other_clinic.id)
    await configure(db_session, test_clinic.id, prof_a.id)
    await configure(db_session, other_clinic.id, prof_b.id)

    headers_a = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}
    headers_b = await _user_headers(db_session, other_clinic.id, "admin")
    await _upload_logo(client, headers_a)
    await _upload_logo(client, headers_b)

    enable_a = await client.patch(
        "/api/v1/settings/online_booking",
        headers=headers_a,
        json={"values": {"logo_includes_name": True}},
    )
    assert enable_a.status_code == 200

    settings_b = await client.get("/api/v1/settings/online_booking", headers=headers_b)
    assert settings_b.status_code == 200
    assert settings_b.json()["data"]["values"] == {"logo_includes_name": False}

    public_a = await client.get(f"/api/v1/online_booking/public/{test_clinic.id}/config")
    public_b = await client.get(f"/api/v1/online_booking/public/{other_clinic.id}/config")
    assert public_a.json()["data"]["branding"]["logo_includes_name"] is True
    assert public_b.json()["data"]["branding"]["logo_includes_name"] is False


@pytest.mark.asyncio
async def test_public_config_does_not_expose_other_clinic_settings(
    client: AsyncClient, db_session: AsyncSession, auth_headers: dict, test_clinic: Clinic
) -> None:
    prof = await professional(db_session, test_clinic.id)
    await configure(db_session, test_clinic.id, prof.id)
    headers = {**auth_headers, "X-Clinic-ID": str(test_clinic.id)}
    await _upload_logo(client, headers)

    test_clinic.settings = {
        **(test_clinic.settings or {}),
        "slot_duration_min": 20,
        "billing": {"bank_account_info": "ES00 1234 5678 9012 3456 7890"},
        "internal_marker": "must-not-leak",
        "online_booking": {
            "logo_includes_name": True,
            "undeclared_extra": "must-not-leak-either",
        },
    }
    await db_session.commit()

    response = await client.get(f"/api/v1/online_booking/public/{test_clinic.id}/config")
    assert response.status_code == 200
    body = response.json()["data"]
    assert set(body["branding"].keys()) == {
        "logo_url",
        "logo_includes_name",
        "accent_color",
        "title_es",
        "intro_es",
        "title_en",
        "intro_en",
    }
    assert body["branding"]["logo_includes_name"] is True
    serialized = response.text
    for secret_marker in ("ES00 1234", "must-not-leak", "undeclared_extra", "slot_duration_min"):
        assert secret_marker not in serialized
