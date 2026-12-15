"""GET /notifications/messages/{id}: message detail for the patient timeline (#1611)."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.service import create_access_token
from app.modules.notifications.models import CommunicationMessage, NotificationTemplate

pytestmark = pytest.mark.asyncio

URL = "/api/v1/notifications/messages"


async def _message(db, clinic, patient, **overrides) -> CommunicationMessage:
    values = {
        "clinic_id": clinic.id,
        "patient_id": patient.id,
        "channel": "email",
        "direction": "outbound",
        "to_address": "patient@test.com",
        "template_key": "appointment_confirmation",
        "message_kind": "template",
        "status": "sent",
        "attempts": 1,
        "sent_at": datetime.now(UTC),
        "context_data": {"locale": "es", "patient_name": "Alex Example", "clinic_name": "Test"},
    }
    values.update(overrides)
    msg = CommunicationMessage(**values)
    db.add(msg)
    await db.commit()
    return msg


async def test_session_text_is_returned_literally(
    client: AsyncClient, auth_headers, db_session, test_clinic, test_patient
):
    msg = await _message(
        db_session,
        test_clinic,
        test_patient,
        channel="whatsapp",
        direction="inbound",
        message_kind="session",
        template_key="inbound",
        to_address="+34666123456",
        body_text="Puedo cambiar la cita?",
        context_data=None,
    )
    res = await client.get(f"{URL}/{msg.id}", headers=auth_headers)
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["channel"] == "whatsapp" and data["direction"] == "inbound"
    assert data["recipient"] == "+34666123456"
    assert data["content"] == {
        "kind": "text",
        "html": None,
        "text": "Puedo cambiar la cita?",
        "rerendered": False,
    }
    assert data["content_unavailable_reason"] is None


async def test_template_email_is_rerendered_from_the_stored_context(
    client: AsyncClient, auth_headers, db_session, test_clinic, test_patient
):
    db_session.add(
        NotificationTemplate(
            clinic_id=test_clinic.id,
            channel="email",
            template_key="appointment_confirmation",
            locale="es",
            subject="Hola {{ patient_name }}",
            body_html="<p>Su cita, {{ patient_name }}</p>",
            body_text="Su cita, {{ patient_name }}",
        )
    )
    user = (await db_session.execute(User.__table__.select())).first()
    msg = await _message(
        db_session, test_clinic, test_patient, triggered_by_user_id=user.id, triggered_by_event=None
    )
    res = await client.get(f"{URL}/{msg.id}", headers=auth_headers)
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["subject"] == "Hola Alex Example"
    assert data["content"]["kind"] == "email"
    assert data["content"]["rerendered"] is True
    assert "Su cita, Alex Example" in data["content"]["html"]
    assert data["content"]["text"] == "Su cita, Alex Example"
    assert data["triggered_by_user_name"] == "Test User"
    assert data["template_key"] == "appointment_confirmation"
    assert data["status"] == "sent" and data["sent_at"] is not None


async def test_bundled_file_template_renders_without_a_clinic_row(
    client: AsyncClient, auth_headers, db_session, test_clinic, test_patient
):
    msg = await _message(db_session, test_clinic, test_patient)
    res = await client.get(f"{URL}/{msg.id}", headers=auth_headers)
    assert res.status_code == 200, res.text
    content = res.json()["data"]["content"]
    assert content["rerendered"] is True and "Alex Example" in content["html"]
    assert res.json()["data"]["subject"]


async def test_whatsapp_template_is_rerendered_as_text(
    client: AsyncClient, auth_headers, db_session, test_clinic, test_patient
):
    db_session.add(
        NotificationTemplate(
            clinic_id=test_clinic.id,
            channel="whatsapp",
            template_key="appointment_confirmation",
            locale="es",
            body_text="Hola {{ patient_name }}, su cita esta confirmada",
        )
    )
    msg = await _message(db_session, test_clinic, test_patient, channel="whatsapp")
    res = await client.get(f"{URL}/{msg.id}", headers=auth_headers)
    assert res.json()["data"]["content"] == {
        "kind": "text",
        "html": None,
        "text": "Hola Alex Example, su cita esta confirmada",
        "rerendered": True,
    }


async def test_failed_message_shows_the_error(
    client: AsyncClient, auth_headers, db_session, test_clinic, test_patient
):
    msg = await _message(
        db_session,
        test_clinic,
        test_patient,
        status="failed",
        attempts=5,
        sent_at=None,
        error_message="SMTP 550 mailbox unavailable",
    )
    data = (await client.get(f"{URL}/{msg.id}", headers=auth_headers)).json()["data"]
    assert data["status"] == "failed"
    assert data["error_message"] == "SMTP 550 mailbox unavailable"
    assert data["status_reason"] is None
    assert data["attempts"] == 5 and data["max_attempts"] == 5


async def test_skipped_message_exposes_the_skip_reason(
    client: AsyncClient, auth_headers, db_session, test_clinic, test_patient
):
    msg = await _message(
        db_session,
        test_clinic,
        test_patient,
        status="skipped",
        attempts=0,
        sent_at=None,
        error_message="appointment_inactive",
    )
    data = (await client.get(f"{URL}/{msg.id}", headers=auth_headers)).json()["data"]
    assert data["status_reason"] == "appointment_inactive"
    assert data["error_message"] is None


async def test_missing_template_gives_null_content_with_a_reason(
    client: AsyncClient, auth_headers, db_session, test_clinic, test_patient
):
    msg = await _message(db_session, test_clinic, test_patient, template_key="deleted_template_key")
    data = (await client.get(f"{URL}/{msg.id}", headers=auth_headers)).json()["data"]
    assert data["content"] is None
    assert data["content_unavailable_reason"] == "template_not_found"


async def test_erased_context_gives_null_content_with_a_reason(
    client: AsyncClient, auth_headers, db_session, test_clinic, test_patient
):
    msg = await _message(db_session, test_clinic, test_patient, context_data=None)
    data = (await client.get(f"{URL}/{msg.id}", headers=auth_headers)).json()["data"]
    assert data["content"] is None
    assert data["content_unavailable_reason"] == "context_unavailable"


async def test_other_clinic_message_is_a_404(
    client: AsyncClient, auth_headers, db_session, test_clinic, test_patient
):
    other = Clinic(id=uuid4(), name="Other Clinic", tax_id="B87654321", settings={})
    db_session.add(other)
    await db_session.commit()
    msg = await _message(db_session, other, test_patient)
    assert (await client.get(f"{URL}/{msg.id}", headers=auth_headers)).status_code == 404
    assert (await client.get(f"{URL}/{uuid4()}", headers=auth_headers)).status_code == 404


async def test_requires_the_logs_permission(
    client: AsyncClient, db_session, test_clinic, test_patient
):
    msg = await _message(db_session, test_clinic, test_patient)
    staff = User(
        email=f"reception-{uuid4().hex[:8]}@test.clinic",
        password_hash="not-a-real-hash",
        first_name="Recep",
        last_name="Staff",
    )
    db_session.add(staff)
    await db_session.flush()
    db_session.add(
        ClinicMembership(user_id=staff.id, clinic_id=test_clinic.id, role="receptionist")
    )
    await db_session.commit()
    token = create_access_token(staff.id, token_version=staff.token_version)
    res = await client.get(f"{URL}/{msg.id}", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 403
