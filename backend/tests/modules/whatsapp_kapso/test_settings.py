"""whatsapp_kapso settings PUT: clearing optional fields, secrets kept."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.email.encryption import decrypt_password
from app.modules.whatsapp_kapso.service import KapsoService

URL = "/api/v1/whatsapp_kapso/settings"


@pytest.mark.asyncio
async def test_null_clears_optional_ids_and_omitted_keys_are_kept(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic
):
    """The settings page sends an emptied business account ID / display number
    as null: that clears them; an omitted key, the phone_number_id and the
    write-only secrets are left alone (#1506)."""
    resp = await client.put(
        URL,
        json={
            "phone_number_id": "PN1",
            "business_account_id": "WABA1",
            "display_phone_number": "+34 600 111 222",
            "api_key": "key-1",
            "webhook_secret": "sec-1",
        },
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text

    # Omitted keys are kept.
    resp = await client.put(URL, json={"phone_number_id": "PN1"}, headers=auth_headers)
    data = resp.json()["data"]
    assert data["business_account_id"] == "WABA1"
    assert data["display_phone_number"] == "+34 600 111 222"

    # What KapsoSettingsPage.vue sends after the user empties both fields.
    resp = await client.put(
        URL,
        json={"phone_number_id": "PN1", "business_account_id": None, "display_phone_number": None},
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["business_account_id"] is None
    assert data["display_phone_number"] is None

    got = (await client.get(URL, headers=auth_headers)).json()["data"]
    assert got["business_account_id"] is None
    assert got["display_phone_number"] is None
    assert got["phone_number_id"] == "PN1"
    assert got["has_api_key"] is True
    assert got["has_webhook_secret"] is True

    row = await KapsoService.get_settings(db_session, test_clinic.id)
    await db_session.refresh(row)
    assert decrypt_password(row.api_key_encrypted) == "key-1"
    assert decrypt_password(row.webhook_secret_encrypted) == "sec-1"

    # With the business account ID gone, template sync refuses cleanly.
    sync = await client.post("/api/v1/whatsapp_kapso/templates/sync", headers=auth_headers)
    assert sync.status_code == 400, sync.text
