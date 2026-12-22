"""whatsapp_evolution public webhook tests (token auth, inbound, receipts, connection)."""

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.models import CommunicationMessage
from app.modules.whatsapp_evolution.models import WhatsappEvolutionSettings

TOKEN = "tok_" + "a" * 40
WEBHOOK = f"/api/v1/whatsapp_evolution/webhook/{TOKEN}"


async def _settings(db, clinic_id, *, active=False):
    s = WhatsappEvolutionSettings(
        clinic_id=clinic_id,
        instance_name=f"dentalpin-{str(clinic_id)[:8]}",
        webhook_token=TOKEN,
        is_active=active,
    )
    db.add(s)
    await db.commit()
    return s


@pytest.mark.asyncio
async def test_unknown_token_is_rejected(
    client: AsyncClient, db_session: AsyncSession, test_clinic
):
    await _settings(db_session, test_clinic.id)
    res = await client.post(
        "/api/v1/whatsapp_evolution/webhook/" + "b" * 44, json={"event": "messages.upsert"}
    )
    assert res.status_code == 404
    # Too short to be a real token: rejected without a lookup.
    res = await client.post("/api/v1/whatsapp_evolution/webhook/short", json={})
    assert res.status_code == 404


@pytest.mark.asyncio
async def test_invalid_json_is_rejected(client: AsyncClient, db_session: AsyncSession, test_clinic):
    await _settings(db_session, test_clinic.id)
    res = await client.post(WEBHOOK, content=b"not json")
    assert res.status_code == 400


@pytest.mark.asyncio
async def test_inbound_message_is_recorded_on_the_patient_thread(
    client: AsyncClient, db_session: AsyncSession, test_patient
):
    await _settings(db_session, test_patient.clinic_id)
    payload = {
        "event": "messages.upsert",
        "data": {
            "key": {
                "remoteJid": test_patient.phone.lstrip("+") + "@s.whatsapp.net",
                "fromMe": False,
                "id": "3EB0IN1",
            },
            "message": {"conversation": "I confirm my appointment"},
            "messageTimestamp": 1788000000,
        },
    }
    res = await client.post(WEBHOOK, json=payload)
    assert res.status_code == 200
    row = (
        await db_session.execute(
            select(CommunicationMessage).where(CommunicationMessage.dedup_key == "3EB0IN1")
        )
    ).scalar_one()
    assert row.direction == "inbound"
    assert row.body_text == "I confirm my appointment"
    assert row.patient_id == test_patient.id


@pytest.mark.asyncio
async def test_own_group_and_empty_messages_are_ignored(
    client: AsyncClient, db_session: AsyncSession, test_patient
):
    await _settings(db_session, test_patient.clinic_id)
    jid = test_patient.phone.lstrip("+") + "@s.whatsapp.net"
    for data in (
        {
            "key": {"remoteJid": jid, "fromMe": True, "id": "own1"},
            "message": {"conversation": "hi"},
        },
        {
            "key": {"remoteJid": "120363@g.us", "fromMe": False, "id": "grp1"},
            "message": {"conversation": "hi"},
        },
        {"key": {"remoteJid": jid, "fromMe": False, "id": "empty1"}, "message": {}},
    ):
        res = await client.post(WEBHOOK, json={"event": "messages.upsert", "data": data})
        assert res.status_code == 200
    rows = (
        (
            await db_session.execute(
                select(CommunicationMessage).where(
                    CommunicationMessage.dedup_key.in_(["own1", "grp1", "empty1"])
                )
            )
        )
        .scalars()
        .all()
    )
    assert rows == []


@pytest.mark.asyncio
async def test_delivery_receipt_updates_outbound_message(
    client: AsyncClient, db_session: AsyncSession, test_patient
):
    await _settings(db_session, test_patient.clinic_id)
    msg = CommunicationMessage(
        clinic_id=test_patient.clinic_id,
        patient_id=test_patient.id,
        channel="whatsapp",
        to_address="+34600111222",
        template_key="appointment_reminder",
        status="sent",
        provider="whatsapp_evolution",
        provider_message_id="3EB0OUT1",
    )
    db_session.add(msg)
    await db_session.commit()

    res = await client.post(
        WEBHOOK,
        json={"event": "messages.update", "data": {"keyId": "3EB0OUT1", "status": "READ"}},
    )
    assert res.status_code == 200
    await db_session.refresh(msg)
    assert msg.status == "read"


@pytest.mark.asyncio
async def test_connection_update_toggles_active_flag(
    client: AsyncClient, db_session: AsyncSession, test_clinic
):
    settings = await _settings(db_session, test_clinic.id)
    res = await client.post(
        WEBHOOK,
        json={
            "event": "connection.update",
            "data": {"state": "open", "wuid": "34600111222@s.whatsapp.net"},
        },
    )
    assert res.status_code == 200
    await db_session.refresh(settings)
    assert settings.is_active is True
    assert settings.connected_number == "+34600111222"

    await client.post(WEBHOOK, json={"event": "connection.update", "data": {"state": "close"}})
    await db_session.refresh(settings)
    assert settings.is_active is False
