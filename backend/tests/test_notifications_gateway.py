"""Tests for the multi-channel notification gateway + channel adapters."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import EventType
from app.modules.notifications.channels import (
    AdapterResult,
    Channel,
    ChannelAdapter,
    SendStatus,
    channel_registry,
)
from app.modules.notifications.channels.email_adapter import EmailAdapter
from app.modules.notifications.gateway import NotificationGateway, _backoff_seconds
from app.modules.notifications.models import (
    ClinicChannelSettings,
    CommunicationMessage,
    NotificationPreference,
    NotificationTemplate,
)
from app.modules.notifications.service import NotificationService


@pytest_asyncio.fixture
async def whatsapp_adapter():
    """A fake WhatsApp adapter that always sends, registered for the test."""

    class FakeWhatsApp:
        channel = Channel.WHATSAPP
        adapter_name = "fake_whatsapp_test"

        async def supports(self, db, clinic_id):  # noqa: ARG002
            return True

        async def send(self, db, msg):  # noqa: ARG002
            return AdapterResult(
                status=SendStatus.SENT, provider="fake_whatsapp", provider_message_id="wamid.x"
            )

    adapter = FakeWhatsApp()
    channel_registry.register(adapter)
    yield adapter
    channel_registry.unregister("fake_whatsapp_test")


async def _email_template(db: AsyncSession, clinic_id, key: str = "appointment_confirmation"):
    tmpl = NotificationTemplate(
        clinic_id=clinic_id,
        channel="email",
        template_key=key,
        locale="es",
        subject="Hola",
        body_html="<p>{{patient_name}}</p>",
        is_system=False,
    )
    db.add(tmpl)
    await db.commit()
    return tmpl


async def _approved_hsm(db: AsyncSession, clinic_id, key: str = "appointment_confirmation"):
    """An approved WhatsApp HSM mapping so proactive WhatsApp is viable."""
    tmpl = NotificationTemplate(
        clinic_id=clinic_id,
        channel="whatsapp",
        template_key=key,
        locale="es",
        provider_template_name="hsm_test",
        provider_template_status="approved",
        is_system=False,
    )
    db.add(tmpl)
    await db.commit()
    return tmpl


async def _channel_settings(
    db: AsyncSession, clinic_id, preferred: str = "whatsapp", fallback: bool = True
):
    settings = await NotificationService.get_or_create_clinic_settings(db, clinic_id)
    settings.preferred_channel = preferred
    settings.fallback_enabled = fallback
    settings.manual_channels = [preferred]
    await db.commit()
    return settings


# --------------------------------------------------------------------------- #
# Adapter contract + registry
# --------------------------------------------------------------------------- #
def test_email_adapter_satisfies_protocol():
    adapter = EmailAdapter()
    assert isinstance(adapter, ChannelAdapter)
    assert adapter.channel == Channel.EMAIL
    assert channel_registry.get_for_channel(Channel.EMAIL) is not None


def test_registry_register_is_idempotent_and_unregisterable():
    class FakeAdapter:
        channel = Channel.WHATSAPP
        adapter_name = "fake_test_adapter"

        async def supports(self, db, clinic_id):  # noqa: ARG002
            return True

        async def send(self, db, msg):  # noqa: ARG002
            return AdapterResult(status=SendStatus.SENT, provider="fake")

    a = FakeAdapter()
    channel_registry.register(a)
    channel_registry.register(a)  # idempotent — no duplicate, no raise
    # last registered for the channel wins
    assert channel_registry.get_for_channel(Channel.WHATSAPP) is a
    assert channel_registry.get_by_name("fake_test_adapter") is a
    channel_registry.unregister("fake_test_adapter")
    # by_name is gone; get_for_channel may still resolve another adapter
    # (e.g. whatsapp_kapso's, registered process-wide at import).
    assert channel_registry.get_by_name("fake_test_adapter") is None


def test_backoff_is_exponential_and_capped():
    assert _backoff_seconds(1) == 60
    assert _backoff_seconds(2) == 120
    assert _backoff_seconds(3) == 240
    assert _backoff_seconds(99) == 3600  # capped at 1h


# --------------------------------------------------------------------------- #
# Enqueue + dispatch (email round-trip through the console provider)
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_enqueue_then_dispatch_sends_email(db_session, test_patient):
    await _email_template(db_session, test_patient.clinic_id)

    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "appointment_confirmation",
        context={},
        patient_id=test_patient.id,
        to_address=test_patient.email,
    )
    assert msg is not None
    assert msg.status == "queued"
    assert msg.channel == "email"
    assert msg.to_address == test_patient.email

    attempted = await NotificationGateway.dispatch_outbox(db_session)
    assert attempted == 1
    await db_session.refresh(msg)
    assert msg.status == "sent"
    assert msg.sent_at is not None
    assert msg.attempts == 1


@pytest.mark.asyncio
async def test_skipped_send_is_recorded_not_retried(monkeypatch, db_session, test_patient):
    """A skipped send (EMAIL_ENABLED=false) is not a failure (#614)."""
    from app.config import settings as app_settings

    monkeypatch.setattr(app_settings, "EMAIL_ENABLED", False)
    monkeypatch.setattr(app_settings, "TESTING", False)
    monkeypatch.setattr(app_settings, "ENVIRONMENT", "production")
    await _email_template(db_session, test_patient.clinic_id)

    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "appointment_confirmation",
        context={},
        patient_id=test_patient.id,
        to_address=test_patient.email,
    )
    assert msg is not None
    assert msg.status == "queued"

    attempted = await NotificationGateway.dispatch_outbox(db_session)
    assert attempted == 1
    await db_session.refresh(msg)
    assert msg.status == "skipped"
    assert msg.next_attempt_at is None
    assert "EMAIL_ENABLED=false" in (msg.error_message or "")


@pytest.mark.asyncio
async def test_manual_delivery_waits_without_retrying(
    db_session, test_patient, whatsapp_adapter, monkeypatch
):
    from unittest.mock import AsyncMock

    await _channel_settings(db_session, test_patient.clinic_id, fallback=False)
    options = {
        "context": {},
        "patient_id": test_patient.id,
        "body_text": "Synthetic appointment reminder",
    }
    blocked = await NotificationGateway.enqueue(
        db_session, test_patient.clinic_id, "manual_reminder_test", **options
    )
    assert blocked.status == "skipped"

    monkeypatch.setattr(whatsapp_adapter, "requires_provider_template", False, raising=False)
    send = AsyncMock(return_value=AdapterResult(status=SendStatus.DEFERRED, provider="fake"))
    monkeypatch.setattr(whatsapp_adapter, "send", send)
    publish = AsyncMock()
    monkeypatch.setattr(NotificationGateway, "_publish", publish)

    msg = await NotificationGateway.enqueue(
        db_session, test_patient.clinic_id, "manual_reminder_test", **options
    )
    assert msg.status == "queued"
    assert msg.channel == "whatsapp"
    assert await NotificationGateway.dispatch_outbox(db_session) == 1
    await db_session.refresh(msg)
    assert msg.status == "awaiting_manual"
    assert msg.sent_at is None
    assert msg.next_attempt_at is None
    assert msg.attempts == 1
    assert send.call_args.args[1].body_text == options["body_text"]
    assert send.call_args.args[1].provider_template_name is None
    assert await NotificationGateway.dispatch_outbox(db_session) == 0
    send.assert_awaited_once()
    publish.assert_awaited_once_with(msg, EventType.NOTIFICATION_QUEUED)


@pytest.mark.asyncio
async def test_explicit_adapter_overrides_registration_order(
    db_session, test_patient, whatsapp_adapter
):
    from copy import copy

    clinic_id = test_patient.clinic_id
    alternate = copy(whatsapp_adapter)
    alternate.adapter_name = "alternate_whatsapp_test"
    channel_registry.register(alternate)
    try:
        assert (
            await NotificationGateway._supporting_adapter(db_session, clinic_id, Channel.WHATSAPP)
            is alternate
        )
        selection = ClinicChannelSettings(
            clinic_id=clinic_id,
            channel="whatsapp",
            adapter_name=whatsapp_adapter.adapter_name,
            is_enabled=True,
        )
        db_session.add(selection)
        await db_session.flush()
        assert (
            await NotificationGateway._supporting_adapter(db_session, clinic_id, Channel.WHATSAPP)
            is whatsapp_adapter
        )

        # Never redirect to another transport when a named adapter is unavailable.
        selection.adapter_name = "uninstalled_adapter"
        await db_session.flush()
        assert (
            await NotificationGateway._supporting_adapter(db_session, clinic_id, Channel.WHATSAPP)
            is None
        )
    finally:
        channel_registry.unregister(alternate.adapter_name)


@pytest.mark.asyncio
async def test_dispatch_rechecks_template_policy_after_adapter_change(
    db_session, test_patient, whatsapp_adapter, monkeypatch
):
    from unittest.mock import AsyncMock

    clinic_id = test_patient.clinic_id
    await _channel_settings(db_session, clinic_id, fallback=False)
    monkeypatch.setattr(whatsapp_adapter, "requires_provider_template", False, raising=False)
    send = AsyncMock()
    monkeypatch.setattr(whatsapp_adapter, "send", send)
    msg = await NotificationGateway.enqueue(
        db_session,
        clinic_id,
        "manual_reminder_test",
        context={},
        patient_id=test_patient.id,
        body_text="Synthetic appointment reminder",
    )
    assert msg.status == "queued"

    monkeypatch.setattr(whatsapp_adapter, "requires_provider_template", True)
    assert await NotificationGateway.dispatch_outbox(db_session) == 1
    await db_session.refresh(msg)
    assert msg.status == "failed"
    assert msg.error_message == "no approved WhatsApp template"
    send.assert_not_awaited()


@pytest.mark.asyncio
async def test_dedup_key_is_idempotent(db_session, test_patient):
    await _email_template(db_session, test_patient.clinic_id)
    key = f"appointment_reminder:{uuid4()}"
    first = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "appointment_confirmation",
        context={},
        patient_id=test_patient.id,
        to_address=test_patient.email,
        dedup_key=key,
    )
    second = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "appointment_confirmation",
        context={},
        patient_id=test_patient.id,
        to_address=test_patient.email,
        dedup_key=key,
    )
    assert first is not None
    assert second is None  # idempotent no-op


# --------------------------------------------------------------------------- #
# Consent
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_do_not_contact_hard_blocks_even_force(db_session, test_patient):
    test_patient.do_not_contact = True
    await db_session.commit()

    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "appointment_confirmation",
        context={},
        patient_id=test_patient.id,
        to_address=test_patient.email,
        force_send=True,
    )
    assert msg is not None
    assert msg.status == "skipped"
    assert msg.error_message == "do_not_contact"


@pytest.mark.asyncio
async def test_email_opt_out_skips(db_session, test_patient):
    """An email-only clinic has nothing left once the patient turns email off."""
    from app.modules.notifications.models import NotificationPreference

    db_session.add(
        NotificationPreference(
            clinic_id=test_patient.clinic_id,
            patient_id=test_patient.id,
            email_enabled=False,
        )
    )
    await db_session.commit()

    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "appointment_confirmation",
        context={},
        patient_id=test_patient.id,
        to_address=test_patient.email,
    )
    assert msg.status == "skipped"
    assert msg.error_message == "no_viable_channel"


# --------------------------------------------------------------------------- #
# Retry / backoff with a failing adapter
# --------------------------------------------------------------------------- #
@pytest_asyncio.fixture
async def failing_email_adapter():
    """Override the email channel with an adapter that always fails."""

    class FailingEmail:
        channel = Channel.EMAIL
        adapter_name = "failing_email_test"

        async def supports(self, db, clinic_id):  # noqa: ARG002
            return True

        async def send(self, db, msg):  # noqa: ARG002
            return AdapterResult(status=SendStatus.FAILED, provider="failing", error_message="boom")

    adapter = FailingEmail()
    channel_registry.register(adapter)
    yield adapter
    channel_registry.unregister("failing_email_test")


@pytest.mark.asyncio
async def test_failed_send_schedules_backoff(db_session, test_patient, failing_email_adapter):
    await _email_template(db_session, test_patient.clinic_id)
    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "appointment_confirmation",
        context={},
        patient_id=test_patient.id,
        to_address=test_patient.email,
    )

    await NotificationGateway.dispatch_outbox(db_session)
    await db_session.refresh(msg)
    assert msg.status == "failed"
    assert msg.attempts == 1
    assert msg.error_message == "boom"
    assert msg.next_attempt_at is not None and msg.next_attempt_at > datetime.now(UTC)

    # A second tick before next_attempt_at must not re-pick the row.
    attempted = await NotificationGateway.dispatch_outbox(db_session)
    assert attempted == 0


@pytest.mark.asyncio
async def test_skipped_send_drops_the_previous_failure_text(db_session, test_patient):
    """A row that failed once, then skipped, must not keep the stale error (#614)."""

    class ControlledEmail:
        channel = Channel.EMAIL
        adapter_name = "controlled_email_test"
        result = AdapterResult(
            status=SendStatus.FAILED, provider="controlled", error_message="boom"
        )

        async def supports(self, db, clinic_id):  # noqa: ARG002
            return True

        async def send(self, db, msg):  # noqa: ARG002
            return self.result

    adapter = ControlledEmail()
    channel_registry.register(adapter)
    try:
        await _email_template(db_session, test_patient.clinic_id)
        msg = await NotificationGateway.enqueue(
            db_session,
            test_patient.clinic_id,
            "appointment_confirmation",
            context={},
            patient_id=test_patient.id,
            to_address=test_patient.email,
        )

        await NotificationGateway.dispatch_outbox(db_session)
        await db_session.refresh(msg)
        assert msg.status == "failed"
        assert msg.error_message == "boom"

        adapter.result = AdapterResult(status=SendStatus.SKIPPED, provider="console")
        msg.next_attempt_at = None
        await db_session.commit()

        await NotificationGateway.dispatch_outbox(db_session)
        await db_session.refresh(msg)
        assert msg.status == "skipped"
        assert msg.error_message is None
    finally:
        channel_registry.unregister("controlled_email_test")


# --------------------------------------------------------------------------- #
# Agent tool wrapper
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_send_notification_tool_enqueues(db_session, test_patient):
    from types import SimpleNamespace

    from app.modules.notifications.tools import SendNotificationArgs, _send_notification

    await _email_template(db_session, test_patient.clinic_id, key="welcome")
    ctx = SimpleNamespace(db=db_session, clinic_id=test_patient.clinic_id, supervisor_id=None)
    result = await _send_notification(
        ctx,
        SendNotificationArgs(patient_id=test_patient.id, notification_type="welcome"),
    )
    assert result["status"] == "queued"
    assert result["channel"] == "email"

    row = (
        await db_session.execute(
            select(CommunicationMessage).where(CommunicationMessage.id == result["message_id"])
        )
    ).scalar_one()
    # tool auto-injected patient_name into context
    assert row.context_data.get("patient_name") == "Test Patient"


# --------------------------------------------------------------------------- #
# 2A — inbound replies + 24h session window
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_record_inbound_reply_opens_window_and_dedups(db_session, test_patient):
    first = await NotificationGateway.record_inbound_reply(
        db_session,
        test_patient.clinic_id,
        channel="whatsapp",
        from_address=test_patient.phone,
        body="Hola, confirmo",
        patient_id=test_patient.id,
        provider_message_id="wamid.inbound.1",
    )
    assert first is not None
    assert first.direction == "inbound"
    assert first.status == "received"
    assert first.body_text == "Hola, confirmo"

    # window is now open
    from app.modules.notifications.service import NotificationService

    prefs = await NotificationService.get_patient_preferences(
        db_session, test_patient.clinic_id, test_patient.id
    )
    assert prefs.last_inbound_at is not None

    # same provider_message_id is idempotent
    dup = await NotificationGateway.record_inbound_reply(
        db_session,
        test_patient.clinic_id,
        channel="whatsapp",
        from_address=test_patient.phone,
        body="dup",
        patient_id=test_patient.id,
        provider_message_id="wamid.inbound.1",
    )
    assert dup is None


@pytest.mark.asyncio
async def test_reply_within_window_enqueues_session(db_session, test_patient, whatsapp_adapter):
    # open the window
    await NotificationGateway.record_inbound_reply(
        db_session,
        test_patient.clinic_id,
        channel="whatsapp",
        from_address=test_patient.phone,
        body="hola",
        patient_id=test_patient.id,
        provider_message_id="wamid.in.2",
    )
    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "reply",
        context={},
        patient_id=test_patient.id,
        channels=["whatsapp"],
        message_kind="session",
        body_text="Le confirmo su cita",
        force_send=True,
    )
    assert msg is not None
    assert msg.status == "queued"
    assert msg.channel == "whatsapp"
    assert msg.message_kind == "session"
    assert msg.body_text == "Le confirmo su cita"


@pytest.mark.asyncio
async def test_reply_outside_window_is_blocked(db_session, test_patient, whatsapp_adapter):
    # window closed: last_inbound_at 25h ago
    db_session.add(
        NotificationPreference(
            clinic_id=test_patient.clinic_id,
            patient_id=test_patient.id,
            last_inbound_at=datetime.now(UTC) - timedelta(hours=25),
        )
    )
    await db_session.commit()
    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "reply",
        context={},
        patient_id=test_patient.id,
        channels=["whatsapp"],
        message_kind="session",
        body_text="tarde",
        force_send=True,
    )
    assert msg.status == "skipped"


@pytest.mark.asyncio
async def test_reply_outside_window_is_allowed_for_session_window_free_adapter(
    db_session, test_patient, whatsapp_adapter
):
    """An adapter without a 24h window (a linked WhatsApp Web session) may
    send a free-form reply even when the patient never wrote first."""
    whatsapp_adapter.session_window_free = True
    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "reply",
        context={},
        patient_id=test_patient.id,
        channels=["whatsapp"],
        message_kind="session",
        body_text="Reminder from the clinic",
        force_send=True,
    )
    assert msg is not None
    assert msg.status == "queued"
    assert msg.message_kind == "session"


@pytest.mark.asyncio
async def test_session_window_free_does_not_override_opt_out_of_session_replies(
    db_session, test_patient, whatsapp_adapter
):
    whatsapp_adapter.session_window_free = True
    whatsapp_adapter.supports_session_replies = False
    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "reply",
        context={},
        patient_id=test_patient.id,
        channels=["whatsapp"],
        message_kind="session",
        body_text="No session replies here",
        force_send=True,
    )
    assert msg.status == "skipped"


@pytest.mark.asyncio
async def test_session_window_free_still_honours_whatsapp_opt_out(
    db_session, test_patient, whatsapp_adapter
):
    """Skipping the 24h window must not skip the patient's opt-out: a
    window-free adapter cannot send a free-form reply to a patient whose
    WhatsApp preference is disabled, not even with force_send."""
    whatsapp_adapter.session_window_free = True
    db_session.add(
        NotificationPreference(
            clinic_id=test_patient.clinic_id,
            patient_id=test_patient.id,
            whatsapp_enabled=False,
        )
    )
    await db_session.commit()

    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "reply",
        context={},
        patient_id=test_patient.id,
        channels=["whatsapp"],
        message_kind="session",
        body_text="Free-form reply",
        force_send=True,
    )
    assert msg.status == "skipped"
    assert msg.error_message == "no_viable_channel"


# --------------------------------------------------------------------------- #
# #287 — clinic preferred channel + fallback ordering
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_clinic_channels_missing_settings_row_is_email_only(db_session, test_clinic):
    """Ponytail: a clinic without a settings row stays email-only."""
    order = await NotificationGateway._clinic_channels(db_session, test_clinic.id)
    assert order == ["email"]


@pytest.mark.asyncio
async def test_clinic_channels_preferred_whatsapp_appends_email_fallback(
    db_session, test_clinic, whatsapp_adapter
):
    await _channel_settings(db_session, test_clinic.id, preferred="whatsapp", fallback=True)
    order = await NotificationGateway._clinic_channels(db_session, test_clinic.id)
    assert order == ["whatsapp", "email"]


@pytest.mark.asyncio
async def test_clinic_channels_no_fallback_is_preferred_only(
    db_session, test_clinic, whatsapp_adapter
):
    await _channel_settings(db_session, test_clinic.id, preferred="whatsapp", fallback=False)
    order = await NotificationGateway._clinic_channels(db_session, test_clinic.id)
    assert order == ["whatsapp"]


@pytest.mark.asyncio
async def test_clinic_channels_fallback_skips_unavailable_whatsapp(db_session, test_clinic):
    """Preferred email + fallback on, but no connected WhatsApp adapter:
    the order must not advertise a channel the clinic cannot use."""
    await _channel_settings(db_session, test_clinic.id, preferred="email", fallback=True)
    order = await NotificationGateway._clinic_channels(db_session, test_clinic.id)
    assert order == ["email"]


# --------------------------------------------------------------------------- #
# #287 bug 11 — missing prefs row must not block proactive WhatsApp
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_missing_prefs_row_does_not_block_whatsapp(
    db_session, test_patient, whatsapp_adapter
):
    """No NotificationPreference row exists: WhatsApp is opt-out like email,
    so a preferred-WhatsApp auto-send still resolves to WhatsApp."""
    await _channel_settings(db_session, test_patient.clinic_id, preferred="whatsapp")
    await _approved_hsm(db_session, test_patient.clinic_id)

    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "appointment_confirmation",
        context={},
        patient_id=test_patient.id,
    )
    assert msg is not None
    assert msg.status == "queued"
    assert msg.channel == "whatsapp"
    assert msg.to_address == test_patient.phone


@pytest.mark.asyncio
async def test_explicit_whatsapp_opt_out_falls_back_to_email(
    db_session, test_patient, whatsapp_adapter
):
    """An explicit whatsapp_enabled=False still blocks proactive WhatsApp;
    with fallback enabled the send lands on email instead."""
    await _channel_settings(db_session, test_patient.clinic_id, preferred="whatsapp")
    await _approved_hsm(db_session, test_patient.clinic_id)
    db_session.add(
        NotificationPreference(
            clinic_id=test_patient.clinic_id,
            patient_id=test_patient.id,
            whatsapp_enabled=False,
        )
    )
    await db_session.commit()

    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "appointment_confirmation",
        context={},
        patient_id=test_patient.id,
    )
    assert msg.status == "queued"
    assert msg.channel == "email"
    assert msg.to_address == test_patient.email


@pytest.mark.asyncio
async def test_explicit_email_opt_out_still_sends_on_whatsapp(
    db_session, test_patient, whatsapp_adapter
):
    """email_enabled=False opts out of email, not of every channel. The
    consent gate used to read it as a global opt-out, so a patient who
    turned email off and kept WhatsApp got no automatic notification."""
    await _channel_settings(db_session, test_patient.clinic_id, preferred="whatsapp")
    await _approved_hsm(db_session, test_patient.clinic_id)
    db_session.add(
        NotificationPreference(
            clinic_id=test_patient.clinic_id,
            patient_id=test_patient.id,
            email_enabled=False,
        )
    )
    await db_session.commit()

    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "appointment_confirmation",
        context={},
        patient_id=test_patient.id,
    )
    assert msg.status == "queued"
    assert msg.channel == "whatsapp"
    assert msg.to_address == test_patient.phone


@pytest.mark.asyncio
async def test_skip_row_carries_preferred_channel_not_email(
    db_session, test_patient, whatsapp_adapter
):
    """Opt-out + fallback off ⇒ nothing viable. The skip row must be labeled
    with the clinic's preferred channel, not a hardcoded 'email'."""
    await _channel_settings(
        db_session, test_patient.clinic_id, preferred="whatsapp", fallback=False
    )
    await _approved_hsm(db_session, test_patient.clinic_id)
    db_session.add(
        NotificationPreference(
            clinic_id=test_patient.clinic_id,
            patient_id=test_patient.id,
            whatsapp_enabled=False,
        )
    )
    await db_session.commit()

    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "appointment_confirmation",
        context={},
        patient_id=test_patient.id,
    )
    assert msg.status == "skipped"
    assert msg.error_message == "no_viable_channel"
    assert msg.channel == "whatsapp"


@pytest.mark.asyncio
async def test_force_send_whatsapp_needs_no_opt_in_but_still_needs_hsm(
    db_session, test_patient, whatsapp_adapter
):
    """A manual (force) WhatsApp send works without a prefs opt-in row, but
    proactive WhatsApp still requires an approved HSM — no direct-text
    fallback, ever."""
    await _channel_settings(db_session, test_patient.clinic_id, preferred="whatsapp")

    # No HSM mapped: not viable, even forced — the send is skipped.
    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "appointment_confirmation",
        context={},
        patient_id=test_patient.id,
        channels=["whatsapp"],
        force_send=True,
    )
    assert msg.status == "skipped"
    assert msg.error_message == "no_viable_channel"

    # With an approved HSM the same forced send queues on WhatsApp.
    await _approved_hsm(db_session, test_patient.clinic_id)
    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "appointment_confirmation",
        context={},
        patient_id=test_patient.id,
        channels=["whatsapp"],
        force_send=True,
    )
    assert msg.status == "queued"
    assert msg.channel == "whatsapp"
    assert msg.to_address == test_patient.phone


@pytest.mark.asyncio
async def test_explicit_whatsapp_opt_out_blocks_even_force_send(
    db_session, test_patient, whatsapp_adapter
):
    """A recorded whatsapp_enabled=False blocks force sends too — the
    reminder cron and the staff Send buttons both pass force_send, and
    neither may override an explicit opt-out (same contract as
    email_enabled)."""
    await _channel_settings(db_session, test_patient.clinic_id, preferred="whatsapp")
    await _approved_hsm(db_session, test_patient.clinic_id)
    db_session.add(
        NotificationPreference(
            clinic_id=test_patient.clinic_id,
            patient_id=test_patient.id,
            whatsapp_enabled=False,
        )
    )
    await db_session.commit()

    msg = await NotificationGateway.enqueue(
        db_session,
        test_patient.clinic_id,
        "appointment_confirmation",
        context={},
        patient_id=test_patient.id,
        channels=["whatsapp"],
        force_send=True,
    )
    assert msg.status == "skipped"
    assert msg.error_message == "no_viable_channel"


@pytest.mark.asyncio
async def test_a_repeated_skip_is_logged_once(db_session, test_patient):
    """The reminder sweep retries every 5 minutes (#1036)."""
    clinic_id, patient_id = test_patient.clinic_id, test_patient.id
    test_patient.do_not_contact = True
    await db_session.commit()
    key = f"appointment_reminder:{uuid4()}"

    async def attempt():
        return await NotificationGateway.enqueue(
            db_session,
            clinic_id,
            "appointment_confirmation",
            context={},
            patient_id=patient_id,
            dedup_key=key,
        )

    first = await attempt()
    again = await attempt()
    assert first.status == again.status == "skipped"
    assert first.id == again.id

    # A skip doesn't use up the reminder: it goes once the block is lifted.
    test_patient.do_not_contact = False
    await _email_template(db_session, clinic_id)
    sent = await attempt()
    assert sent is not None and sent.status == "queued"


@pytest.mark.asyncio
async def test_the_thread_keeps_its_newest_messages(db_session, test_patient):
    """Past the limit the oldest drop out, not the reply that just arrived (#1036)."""
    now = datetime.now(UTC)
    for i in range(4):
        db_session.add(
            CommunicationMessage(
                clinic_id=test_patient.clinic_id,
                patient_id=test_patient.id,
                channel="sms",
                to_address="+34600000000",
                template_key="manual",
                body_text=str(i),
                status="sent",
                created_at=now - timedelta(minutes=10 - i),
            )
        )
    await db_session.commit()

    thread = await NotificationService.list_conversation(
        db_session, test_patient.clinic_id, test_patient.id, limit=2
    )
    assert [message.body_text for message in thread] == ["2", "3"]
