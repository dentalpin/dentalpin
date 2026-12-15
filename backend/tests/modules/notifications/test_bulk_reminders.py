"""Home reminders share the sweep's delivery rules and idempotency."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.config import settings
from app.core.auth.models import Clinic, ClinicMembership
from app.modules.agenda.models import Appointment
from app.modules.notifications import tasks
from app.modules.notifications.models import (
    ClinicChannelSettings,
    ClinicNotificationSettings,
    CommunicationMessage,
    NotificationPreference,
    NotificationTemplate,
)

URL = "/api/v1/notifications/appointment-reminders"
pytestmark = pytest.mark.asyncio


async def visit(db, patient, **changes):
    start = datetime.now(UTC) + timedelta(hours=4)
    row = Appointment(
        clinic_id=patient.clinic_id,
        patient_id=patient.id,
        professional_id=await db.scalar(select(ClinicMembership.user_id)),
        start_time=start,
        end_time=start + timedelta(minutes=30),
    )
    for key, value in changes.items():
        setattr(row, key, value)
    db.add(row)
    await db.flush()
    return str(row.id)


@pytest.mark.parametrize("channels", [["email"], ["whatsapp"], None])
async def test_bulk_and_scheduler(client, db_session, auth_headers, test_patient, channels):
    db = db_session
    cid = test_patient.clinic_id
    db.add(
        ClinicChannelSettings(
            clinic_id=cid, channel="whatsapp", adapter_name="whatsapp_manual", is_enabled=True
        )
    )
    db.add(
        NotificationPreference(
            clinic_id=cid, patient_id=test_patient.id, whatsapp_opt_in_at=datetime.now(UTC)
        )
    )
    db.add(ClinicNotificationSettings(clinic_id=cid, preferred_channel="whatsapp"))
    for channel in ["email", "whatsapp"]:
        db.add(
            NotificationTemplate(
                clinic_id=cid,
                channel=channel,
                template_key="appointment_reminder",
                locale="es",
                body_text="Reminder",
                body_html="<p>Reminder</p>",
                subject="Reminder",
            )
        )
    aid = await visit(db, test_patient)
    await db.commit()
    body = {"appointment_ids": [aid]}
    preview = (await client.post(URL + "/preview", json=body, headers=auth_headers)).json()["data"]
    assert preview["contacts"][aid] == {"phone": True, "email": True, "whatsapp": True}
    body["channels"] = channels
    response = await client.post(URL, json=body, headers=auth_headers)
    assert response.json()["data"]["prepared"] == [aid]
    again = await client.post(URL, json=body, headers=auth_headers)
    assert again.json()["data"]["skipped"] == {aid: "duplicate"}
    assert await tasks._remind_clinic(db, cid, 24) == (0, 1)
    msg = (
        await db.scalars(
            select(CommunicationMessage).where(
                CommunicationMessage.template_key == "appointment_reminder"
            )
        )
    ).one()
    assert msg.channel == ("email" if channels == ["email"] else "whatsapp")
    if msg.channel == "whatsapp":
        assert msg.status == "awaiting_manual"


async def test_filters_and_consent(client, db_session, auth_headers, test_patient, monkeypatch):
    db = db_session
    cid = test_patient.clinic_id
    other = Clinic(id=uuid4(), name="Other", tax_id="TEST-OTHER")
    db.add(other)
    db.add(
        ClinicChannelSettings(
            clinic_id=cid, channel="whatsapp", adapter_name="whatsapp_manual", is_enabled=True
        )
    )
    aid = await visit(db, test_patient)
    excluded = [
        await visit(db, test_patient, clinic_id=other.id),
        await visit(db, test_patient, status="confirmed"),
        await visit(db, test_patient, start_time=datetime.now(UTC) - timedelta(hours=1)),
    ]
    await db.commit()
    body = {"appointment_ids": [aid, *excluded], "channels": ["whatsapp"]}
    result = (await client.post(URL, json=body, headers=auth_headers)).json()["data"]
    assert result["skipped"] == {aid: "consent", **dict.fromkeys(excluded, "unavailable")}
    test_patient.phone = None
    await db.commit()
    result = (await client.post(URL, json=body, headers=auth_headers)).json()["data"]
    assert result["skipped"][aid] == "channel"
    monkeypatch.setattr(settings, "EMAIL_ENABLED", False)
    preview = (await client.post(URL + "/preview", json=body, headers=auth_headers)).json()["data"]
    assert preview["channels"] == ["whatsapp"]
    assert list(preview["contacts"]) == [aid]


async def test_permissions(client, db_session, auth_headers, test_patient):
    membership = await db_session.scalar(select(ClinicMembership))
    membership.role = "hygienist"
    await db_session.commit()
    for path in [URL, URL + "/preview"]:
        response = await client.post(
            path, json={"appointment_ids": [str(uuid4())]}, headers=auth_headers
        )
        assert response.status_code == 403


async def test_auto_falls_back_to_email_without_opt_in(
    client, db_session, auth_headers, test_patient
):
    cid = test_patient.clinic_id
    aid = await visit(db_session, test_patient)
    body = {"appointment_ids": [aid], "channels": None}
    preview = (await client.post(URL + "/preview", json=body, headers=auth_headers)).json()["data"]
    assert preview["channels"] == ["email"]
    db_session.add(
        ClinicChannelSettings(
            clinic_id=cid, channel="whatsapp", adapter_name="whatsapp_manual", is_enabled=True
        )
    )
    db_session.add(
        ClinicNotificationSettings(
            clinic_id=cid, preferred_channel="whatsapp", fallback_enabled=True
        )
    )
    await db_session.commit()
    result = (await client.post(URL, json=body, headers=auth_headers)).json()["data"]
    assert result["prepared"] == [aid]
    msg = await db_session.scalar(
        select(CommunicationMessage).where(
            CommunicationMessage.dedup_key == f"appointment_reminder:{aid}"
        )
    )
    assert msg.channel == "email"
