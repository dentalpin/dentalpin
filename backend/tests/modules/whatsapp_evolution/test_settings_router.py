"""whatsapp_evolution settings API tests (connect, status, disconnect, permissions)."""

from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.core.auth.models import ClinicMembership, User
from app.core.auth.service import create_access_token, hash_password
from app.modules.whatsapp_evolution import client as evo_client

BASE = "/api/v1/whatsapp_evolution"


@pytest.fixture
def evolution_env(monkeypatch):
    monkeypatch.setenv("EVOLUTION_API_URL", "https://evolution.example.com")
    monkeypatch.setenv("EVOLUTION_API_KEY", "global-key")


class _FakeEvolution:
    """Just enough of the Evolution v2 API for the connect flow."""

    def __init__(self, *, exists=False, state="close"):
        self.exists = exists
        self.state = state
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, method, path, json=None, params=None):
        self.calls.append((method, path))
        if path.startswith("/instance/connectionState/"):
            if not self.exists:
                raise evo_client.EvolutionError("HTTP 404: not found")
            return {"instance": {"state": self.state}}
        if path == "/instance/create":
            self.exists = True
            return {"qrcode": {"base64": "data:image/png;base64,QR"}}
        if path.startswith("/instance/connect/"):
            return {"base64": "data:image/png;base64,QR2"}
        if path.startswith("/instance/fetchInstances"):
            return [{"ownerJid": "34600111222@s.whatsapp.net", "profileName": "Clinic"}]
        return {}


@pytest.mark.asyncio
async def test_settings_without_server_reports_not_configured(
    client: AsyncClient, auth_headers, test_clinic, monkeypatch
):
    monkeypatch.delenv("EVOLUTION_API_URL", raising=False)
    monkeypatch.delenv("EVOLUTION_API_KEY", raising=False)
    res = await client.get(f"{BASE}/settings", headers=auth_headers)
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["server_configured"] is False
    assert data["instance_name"] is None
    assert data["is_active"] is False

    res = await client.post(f"{BASE}/connect", headers=auth_headers)
    assert res.status_code == 400


@pytest.mark.asyncio
async def test_connect_creates_instance_and_returns_qr(
    client: AsyncClient, auth_headers, test_clinic, evolution_env, monkeypatch
):
    fake = _FakeEvolution()
    monkeypatch.setattr(evo_client, "request", fake)

    res = await client.post(f"{BASE}/connect", headers=auth_headers)
    assert res.status_code == 200, res.text
    assert res.json()["data"] == {"state": "connecting", "qr": "data:image/png;base64,QR"}
    assert ("POST", "/instance/create") in fake.calls
    assert any(path.startswith("/webhook/set/") for _, path in fake.calls)

    res = await client.get(f"{BASE}/settings", headers=auth_headers)
    data = res.json()["data"]
    assert data["server_configured"] is True
    assert data["instance_name"] == f"dentalpin-{str(test_clinic.id)[:8]}"
    assert data["is_active"] is False


@pytest.mark.asyncio
async def test_status_open_marks_active_and_stores_number(
    client: AsyncClient, auth_headers, test_clinic, evolution_env, monkeypatch
):
    fake = _FakeEvolution()
    monkeypatch.setattr(evo_client, "request", fake)
    await client.post(f"{BASE}/connect", headers=auth_headers)

    fake.state = "open"
    res = await client.get(f"{BASE}/settings", headers=auth_headers)
    data = res.json()["data"]
    assert data["state"] == "open"
    assert data["is_active"] is True
    assert data["connected_number"] == "+34600111222"
    assert data["profile_name"] == "Clinic"


@pytest.mark.asyncio
async def test_connect_surfaces_server_errors_as_502(
    client: AsyncClient, auth_headers, test_clinic, evolution_env, monkeypatch
):
    async def down(method, path, json=None, params=None):
        raise evo_client.EvolutionError("evolution_unreachable: boom")

    monkeypatch.setattr(evo_client, "request", down)
    res = await client.post(f"{BASE}/connect", headers=auth_headers)
    assert res.status_code == 502


@pytest.mark.asyncio
async def test_disconnect_clears_connection(
    client: AsyncClient, auth_headers, test_clinic, evolution_env, monkeypatch
):
    fake = _FakeEvolution()
    monkeypatch.setattr(evo_client, "request", fake)
    await client.post(f"{BASE}/connect", headers=auth_headers)
    fake.state = "open"
    await client.get(f"{BASE}/settings", headers=auth_headers)

    res = await client.post(f"{BASE}/disconnect", headers=auth_headers)
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["is_active"] is False
    assert data["connected_number"] is None
    assert ("DELETE", f"/instance/logout/dentalpin-{str(test_clinic.id)[:8]}") in fake.calls


@pytest.mark.asyncio
async def test_test_endpoint_requires_connection_then_sends(
    client: AsyncClient, auth_headers, test_clinic, evolution_env, monkeypatch
):
    fake = _FakeEvolution()
    monkeypatch.setattr(evo_client, "request", fake)
    await client.post(f"{BASE}/connect", headers=auth_headers)

    res = await client.post(
        f"{BASE}/test", json={"to_number": "+34600112233"}, headers=auth_headers
    )
    assert res.status_code == 200
    assert res.json()["data"] == {"success": False, "error": "not_connected"}

    fake.state = "open"
    await client.get(f"{BASE}/settings", headers=auth_headers)
    res = await client.post(
        f"{BASE}/test", json={"to_number": "+34600112233"}, headers=auth_headers
    )
    assert res.json()["data"] == {"success": True, "error": None}
    assert any(path.startswith("/message/sendText/") for _, path in fake.calls)


@pytest.mark.asyncio
async def test_settings_require_permission(
    client: AsyncClient, db_session, test_clinic, evolution_env
):
    # Receptionists have no whatsapp_evolution permissions.
    user = User(
        id=uuid4(),
        email="recep@example.com",
        password_hash=hash_password("ReceptionPass1234"),
        first_name="Re",
        last_name="Cept",
        is_active=True,
        token_version=0,
    )
    db_session.add(user)
    await db_session.flush()
    db_session.add(
        ClinicMembership(id=uuid4(), user_id=user.id, clinic_id=test_clinic.id, role="receptionist")
    )
    await db_session.commit()
    headers = {"Authorization": f"Bearer {create_access_token(user.id, token_version=0)}"}

    assert (await client.get(f"{BASE}/settings", headers=headers)).status_code == 403
    assert (await client.post(f"{BASE}/connect", headers=headers)).status_code == 403
    assert (await client.post(f"{BASE}/disconnect", headers=headers)).status_code == 403
    res = await client.post(f"{BASE}/test", json={"to_number": "+34600112233"}, headers=headers)
    assert res.status_code == 403


@pytest.mark.asyncio
async def test_settings_require_authentication(client: AsyncClient):
    assert (await client.get(f"{BASE}/settings")).status_code in (401, 403)
