"""Staff alerts use the committed outbox and a patient-free template contract."""

from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from booking_helpers import configure, dispatch, professional, tomorrow_at
from pydantic import ValidationError
from sqlalchemy import inspect, select

from app.config import settings
from app.core.email.providers.base import EmailResult, EmailStatus
from app.core.email.service import email_service
from app.modules.notifications.channels import Channel
from app.modules.notifications.gateway import NotificationGateway
from app.modules.notifications.models import CommunicationMessage, NotificationTemplate
from app.modules.notifications.template_editor import TemplateEditor, TemplatePreviewRequest
from app.modules.online_booking.migrations.versions import ob_0006_staff_alert as migration
from app.modules.online_booking.models import BookingRequest
from app.modules.online_booking.schemas import SettingsInput
from app.modules.online_booking.service import BookingService, digest

ADDRESSES = ["desk@example.org", "office@example.org"]


def test_recipients():
    assert SettingsInput().staff_emails == []
    assert SettingsInput(staff_emails=[*ADDRESSES, " DESK@example.org "]).staff_emails == ADDRESSES
    for invalid in [["missing-domain"], [f"user{i}@example.org" for i in range(11)]]:
        with pytest.raises(ValidationError):
            SettingsInput(staff_emails=invalid)


def _roundtrip(conn):
    with Operations.context(MigrationContext.configure(conn)):
        migration.downgrade()
        assert "staff_emails" not in {
            c["name"] for c in inspect(conn).get_columns("online_booking_settings")
        }
        assert (
            conn.scalar(
                select(NotificationTemplate.id).where(
                    NotificationTemplate.template_key == "booking_staff_alert"
                )
            )
            is None
        )
        migration.upgrade()


@pytest_asyncio.fixture
async def pending(db_session, test_clinic, monkeypatch):
    monkeypatch.setattr(
        settings, "ALLOWED_ORIGINS", "https://staff.example.org/,https://other.example.org"
    )
    user = await professional(db_session, test_clinic.id)
    config = await configure(db_session, test_clinic.id, user.id)
    start = tomorrow_at(12)
    item = BookingRequest(
        clinic_id=test_clinic.id,
        professional_id=user.id,
        start_time=start,
        end_time=start + timedelta(minutes=30),
        reason="checkup",
        token_hash=digest("secret-link"),
        confirmation_deadline=tomorrow_at(10),
        contact_name="Private Patient",
        contact_phone="private-phone",
        contact_email="private@example.org",
        comment="private-comment",
        language="en",
    )
    db_session.add(item)
    await db_session.commit()
    return config, item


@pytest.mark.asyncio
async def test_migration_and_editor(db_session, test_clinic, pending):
    conn = await db_session.connection()
    await conn.run_sync(_roundtrip)
    await conn.run_sync(_roundtrip)
    assert (await BookingService.get_settings(db_session, test_clinic.id)).staff_emails == []
    for locale, subject in [("es", "Nueva solicitud"), ("en", "New online")]:
        editor = TemplateEditor(
            db_session, test_clinic, "booking_staff_alert", locale, Channel.EMAIL
        )
        selection = await editor.selection()
        assert {field.key for field in selection.variables} == {
            "appointment_date",
            "appointment_time",
            "professional_name",
            "reason",
            "inbox_url",
        }
        assert selection.current.subject.startswith(subject)
        selection.current.subject = "Updated"
        await editor.save(selection.current)
        preview = await editor.preview(TemplatePreviewRequest())
        assert preview.subject == "Updated"
        assert "https://example.org/online-booking" in preview.body_html


@pytest.mark.asyncio
async def test_disabled(db_session, pending):
    config, item = pending
    await BookingService.confirm(db_session, config.clinic_id, "secret-link")
    assert await dispatch(db_session) == 0
    assert item.status == "confirmed"


@pytest.mark.asyncio
async def test_rollback_discards_alerts(db_session, pending):
    config, item = pending
    config.staff_emails = ADDRESSES
    await db_session.commit()
    await BookingService.confirm(db_session, config.clinic_id, "secret-link")
    assert await db_session.scalar(select(CommunicationMessage.id))
    await db_session.rollback()
    assert await dispatch(db_session) == 0
    await db_session.refresh(item)
    assert item.status == "pending_confirmation"


@pytest.mark.asyncio
async def test_staff_messages(db_session, pending, monkeypatch):
    config, item = pending
    await (await db_session.connection()).run_sync(_roundtrip)
    provider = AsyncMock()
    provider.send.return_value = EmailResult(status=EmailStatus.SUCCESS, provider="test")
    resolve = AsyncMock(return_value=provider)
    monkeypatch.setattr(email_service, "create_provider_for_clinic", resolve)
    config.staff_emails = ADDRESSES
    await BookingService.confirm(db_session, config.clinic_id, "secret-link")
    provider.send.assert_not_awaited()
    assert await dispatch(db_session) == 2
    assert resolve.await_count == 2
    resolve.assert_awaited_with(db_session, config.clinic_id)
    delivery = [call.args[0] for call in provider.send.await_args_list]
    assert {m.to_email for m in delivery} == set(ADDRESSES)
    for message in delivery:
        assert not message.cc and not message.bcc
        for body in [message.body_html, message.body_text]:
            assert "https://staff.example.org/online-booking" in body
            assert "Test Professional" in body and "Revisión" in body
            assert "private" not in body.lower() and "secret-link" not in body
            assert all(address not in body for address in ADDRESSES)
    for row in await db_session.scalars(select(CommunicationMessage)):
        assert row.status == "sent"
        assert row.patient_id is None and row.clinic_id == item.clinic_id
        assert set(row.context_data) == {
            "appointment_date",
            "appointment_time",
            "reason",
            "professional_name",
            "inbox_url",
            "locale",
        }


@pytest.mark.asyncio
async def test_failure_isolation(db_session, pending, monkeypatch):
    config, item = pending
    await (await db_session.connection()).run_sync(_roundtrip)
    config.staff_emails = ADDRESSES
    enqueue = NotificationGateway.enqueue
    attempts = []

    async def flaky(*args, **kwargs):
        if kwargs["to_address"] == ADDRESSES[0]:
            raise RuntimeError("enqueue failed")
        return await enqueue(*args, **kwargs)

    async def unavailable(message, **kwargs):
        attempts.append(message.to_email)
        raise OSError("SMTP unavailable")

    monkeypatch.setattr(NotificationGateway, "enqueue", flaky)
    monkeypatch.setattr(email_service, "send", unavailable)
    result = await BookingService.confirm(db_session, config.clinic_id, "secret-link")
    assert result["status"] == "confirmed"
    await dispatch(db_session)
    assert attempts == ADDRESSES[1:]
    await db_session.refresh(item)
    assert item.status == "confirmed" and item.token_hash is None
