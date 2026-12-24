"""Tests for clinic setting ``care_without_consent`` (#1722)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.auth.models import ClinicMembership, User
from app.core.auth.service import create_access_token, hash_password
from app.modules.agenda.models import Appointment
from app.modules.notifications import bulk_reminders
from app.modules.notifications.channels import AdapterResult, Channel, SendStatus, channel_registry
from app.modules.notifications.gateway import NotificationGateway
from app.modules.notifications.handlers import NotificationHandlers
from app.modules.notifications.models import (
    ClinicChannelSettings,
    CommunicationMessage,
    NotificationPreference,
)
from app.modules.notifications.service import (
    CARE_NOTIFICATION_TYPES,
    NotificationService,
    build_manual_send_context,
    is_care_type,
)
from app.modules.notifications.tasks import enqueue_reminder

SYNTHETIC_EMAIL = "care-synth@example.test"
SYNTHETIC_PHONE = "+34600111222"


class _StubEmailAdapter:
    channel = Channel.EMAIL
    adapter_name = "stub_care_email"

    def __init__(self) -> None:
        self.supports = AsyncMock(return_value=True)
        self.send = AsyncMock(return_value=AdapterResult(SendStatus.SENT, self.adapter_name))


class _StubSmsAdapter:
    channel = Channel.SMS
    adapter_name = "stub_care_sms"

    def __init__(self) -> None:
        self.supports = AsyncMock(return_value=True)
        self.send = AsyncMock(return_value=AdapterResult(SendStatus.SENT, self.adapter_name))


class _StubManualWhatsAppAdapter:
    channel = Channel.WHATSAPP
    adapter_name = "stub_care_whatsapp_manual"
    requires_whatsapp_opt_in = True
    requires_provider_template = False
    supports_session_replies = False
    manual_delivery = True

    def __init__(self) -> None:
        self.supports = AsyncMock(return_value=True)
        self.normalize_recipient = AsyncMock(side_effect=lambda _db, _cid, phone: phone)
        self.send = AsyncMock(
            return_value=AdapterResult(
                SendStatus.DEFERRED,
                self.adapter_name,
                body_text="Synthetic appointment notice",
            )
        )


@pytest.fixture
async def stub_channels(db_session, test_clinic):
    email = _StubEmailAdapter()
    sms = _StubSmsAdapter()
    whatsapp = _StubManualWhatsAppAdapter()
    for adapter in (email, sms, whatsapp):
        channel_registry.register(adapter)
        db_session.add(
            ClinicChannelSettings(
                clinic_id=test_clinic.id,
                channel=adapter.channel.value,
                adapter_name=adapter.adapter_name,
            )
        )
    await db_session.flush()
    try:
        yield email, sms, whatsapp
    finally:
        for adapter in (email, sms, whatsapp):
            channel_registry.unregister(adapter.adapter_name)


async def _set_care_without_consent(db, clinic_id, enabled: bool):
    settings = await NotificationService.update_clinic_settings(
        db, clinic_id, {"care_without_consent": enabled}
    )
    return settings


async def _make_enrolled_unsigned_prefs(db, patient, **overrides) -> NotificationPreference:
    prefs = await NotificationService.get_or_create_patient_preferences(
        db, patient.clinic_id, patient.id, commit=False
    )
    prefs.verified_consents = {}
    prefs.email_enabled = overrides.get("email_enabled", True)
    prefs.sms_enabled = overrides.get("sms_enabled", True)
    prefs.whatsapp_enabled = overrides.get("whatsapp_enabled", True)
    prefs.whatsapp_opt_in_at = overrides.get("whatsapp_opt_in_at", None)
    prefs.sms_opt_in_at = overrides.get("sms_opt_in_at", None)
    prefs.preferences = dict(overrides.get("preferences", {}))
    await db.flush()
    return prefs


def test_care_types_constant_and_helper():
    assert CARE_NOTIFICATION_TYPES == (
        "appointment_confirmation",
        "appointment_reminder",
        "appointment_cancelled",
    )
    for care_type in CARE_NOTIFICATION_TYPES:
        assert is_care_type(care_type) is True
    for non_care in (
        "budget_sent",
        "budget_accepted",
        "budget_reminder",
        "invoice_sent",
        "recall_reminder",
        "welcome",
    ):
        assert is_care_type(non_care) is False


@pytest.mark.asyncio
async def test_setting_off_preserves_existing_verified_consent_and_whatsapp_opt_in_blocks(
    db_session, test_clinic, test_patient, stub_channels
):
    test_patient.email = SYNTHETIC_EMAIL
    test_patient.phone = SYNTHETIC_PHONE
    await db_session.flush()

    clinic_settings = await NotificationService.get_or_create_clinic_settings(
        db_session, test_clinic.id
    )
    assert clinic_settings.care_without_consent is False

    # Enrolled without signing: email, SMS and manual WhatsApp all skipped.
    prefs = await _make_enrolled_unsigned_prefs(db_session, test_patient)
    assert not NotificationService.verified_consent_allows(
        prefs, test_patient, "email", "appointment_reminder", care_without_consent=False
    )
    assert not await NotificationGateway.has_whatsapp_consent(
        db_session, test_clinic.id, test_patient, "appointment_reminder"
    )

    for channel in ("email", "sms", "whatsapp"):
        msg = await NotificationGateway.enqueue(
            db_session,
            test_clinic.id,
            "appointment_reminder",
            context={"patient_name": "Alex Example"},
            patient_id=test_patient.id,
            channels=[channel],
            force_send=True,
        )
        assert msg is not None
        assert msg.status == "skipped"
        assert msg.error_message == "no_viable_channel"

    # Unenrolled patient without whatsapp_opt_in_at still skipped on manual WhatsApp.
    prefs.verified_consents = None
    await db_session.flush()
    wa_msg = await NotificationGateway.enqueue(
        db_session,
        test_clinic.id,
        "appointment_reminder",
        context={"patient_name": "Alex Example"},
        patient_id=test_patient.id,
        channels=["whatsapp"],
        force_send=True,
    )
    assert wa_msg is not None
    assert wa_msg.status == "skipped"


@pytest.mark.asyncio
async def test_setting_on_allows_care_notices_for_enrolled_unsigned_across_channels(
    db_session, test_clinic, test_patient, stub_channels
):
    email_adapter, sms_adapter, wa_adapter = stub_channels
    test_patient.email = SYNTHETIC_EMAIL
    test_patient.phone = SYNTHETIC_PHONE
    await _set_care_without_consent(db_session, test_clinic.id, True)
    await _make_enrolled_unsigned_prefs(db_session, test_patient)
    await db_session.commit()

    # Email reminder -> queued -> sent.
    email_msg = await NotificationGateway.enqueue(
        db_session,
        test_clinic.id,
        "appointment_reminder",
        context={"patient_name": "Alex Example"},
        patient_id=test_patient.id,
        channels=["email"],
        force_send=True,
    )
    assert email_msg is not None and email_msg.status == "queued"

    # SMS confirmation -> queued -> sent.
    sms_msg = await NotificationGateway.enqueue(
        db_session,
        test_clinic.id,
        "appointment_confirmation",
        context={"patient_name": "Alex Example"},
        patient_id=test_patient.id,
        channels=["sms"],
        force_send=True,
    )
    assert sms_msg is not None and sms_msg.status == "queued"

    # Manual WhatsApp cancellation (no whatsapp_opt_in_at) -> queued -> awaiting_manual.
    wa_msg = await NotificationGateway.enqueue(
        db_session,
        test_clinic.id,
        "appointment_cancelled",
        context={"patient_name": "Alex Example"},
        patient_id=test_patient.id,
        channels=["whatsapp"],
        force_send=True,
    )
    assert wa_msg is not None and wa_msg.status == "queued"
    await db_session.commit()

    attempted = await NotificationGateway.dispatch_outbox(db_session)
    assert attempted == 3

    await db_session.refresh(email_msg)
    await db_session.refresh(sms_msg)
    await db_session.refresh(wa_msg)
    assert email_msg.status == "sent"
    assert sms_msg.status == "sent"
    assert wa_msg.status == "awaiting_manual"
    assert email_adapter.send.await_count == 1
    assert sms_adapter.send.await_count == 1
    assert wa_adapter.send.await_count == 1


@pytest.mark.asyncio
async def test_setting_on_allows_manual_whatsapp_care_notice_without_prefs_row(
    db_session, test_clinic, test_patient, stub_channels
):
    test_patient.phone = SYNTHETIC_PHONE
    await _set_care_without_consent(db_session, test_clinic.id, True)
    await db_session.commit()

    msg = await NotificationGateway.enqueue(
        db_session,
        test_clinic.id,
        "appointment_reminder",
        context={"patient_name": "Alex Example"},
        patient_id=test_patient.id,
        channels=["whatsapp"],
        force_send=True,
    )
    assert msg is not None and msg.status == "queued"
    await db_session.commit()

    await NotificationGateway.dispatch_outbox(db_session)
    await db_session.refresh(msg)
    assert msg.status == "awaiting_manual"


@pytest.mark.asyncio
async def test_care_email_rechecks_recipient_without_preferences(
    db_session, test_clinic, test_patient, stub_channels
):
    test_patient.email = SYNTHETIC_EMAIL
    await _set_care_without_consent(db_session, test_clinic.id, True)
    await db_session.commit()
    queued = await NotificationGateway.enqueue(
        db_session,
        test_clinic.id,
        "appointment_reminder",
        context={},
        patient_id=test_patient.id,
        channels=["email"],
        force_send=True,
    )
    assert queued is not None and queued.status == "queued"

    test_patient.email = "changed-synth@example.test"
    await db_session.commit()
    await NotificationGateway.dispatch_outbox(db_session)
    await db_session.refresh(queued)
    assert queued.status == "skipped"
    assert queued.error_message == "verified_consent_required"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "non_care_type", ["budget_sent", "recall_reminder", "invoice_sent", "welcome"]
)
async def test_setting_on_keeps_non_care_types_blocked(
    db_session, test_clinic, test_patient, stub_channels, non_care_type
):
    test_patient.email = SYNTHETIC_EMAIL
    test_patient.phone = SYNTHETIC_PHONE
    await _set_care_without_consent(db_session, test_clinic.id, True)
    await _make_enrolled_unsigned_prefs(db_session, test_patient)

    for channel in ("email", "sms", "whatsapp"):
        msg = await NotificationGateway.enqueue(
            db_session,
            test_clinic.id,
            non_care_type,
            context={"patient_name": "Alex Example"},
            patient_id=test_patient.id,
            channels=[channel],
            force_send=True,
        )
        assert msg is not None
        assert msg.status == "skipped"


@pytest.mark.asyncio
async def test_setting_on_still_enforces_all_hard_blocks(
    db_session, test_clinic, test_patient, stub_channels
):
    _, _, wa_adapter = stub_channels
    test_patient.email = SYNTHETIC_EMAIL
    test_patient.phone = SYNTHETIC_PHONE
    await _set_care_without_consent(db_session, test_clinic.id, True)
    prefs = await _make_enrolled_unsigned_prefs(db_session, test_patient)

    # 1. do_not_contact blocks all channels.
    test_patient.do_not_contact = True
    await db_session.flush()
    blocked_dnc = await NotificationGateway.enqueue(
        db_session,
        test_clinic.id,
        "appointment_reminder",
        context={"patient_name": "Alex Example"},
        patient_id=test_patient.id,
        channels=["email", "sms", "whatsapp"],
        force_send=True,
    )
    assert blocked_dnc is not None and blocked_dnc.status == "skipped"
    assert blocked_dnc.error_message == "do_not_contact"
    test_patient.do_not_contact = False

    # 2. Per-type opt-out blocks even under force_send.
    prefs.preferences = {"appointment_reminder": False}
    await db_session.flush()
    blocked_type = await NotificationGateway.enqueue(
        db_session,
        test_clinic.id,
        "appointment_reminder",
        context={"patient_name": "Alex Example"},
        patient_id=test_patient.id,
        channels=["email", "sms", "whatsapp"],
        force_send=True,
    )
    assert blocked_type is not None and blocked_type.status == "skipped"
    assert blocked_type.error_message == "patient_opted_out_of_appointment_reminder"
    prefs.preferences = {}

    # 3. Explicit channel opt-out blocks that channel.
    for channel, attr in (
        ("email", "email_enabled"),
        ("sms", "sms_enabled"),
        ("whatsapp", "whatsapp_enabled"),
    ):
        setattr(prefs, attr, False)
        await db_session.flush()
        blocked_ch = await NotificationGateway.enqueue(
            db_session,
            test_clinic.id,
            "appointment_reminder",
            context={"patient_name": "Alex Example"},
            patient_id=test_patient.id,
            channels=[channel],
            force_send=True,
        )
        assert blocked_ch is not None and blocked_ch.status == "skipped"
        setattr(prefs, attr, True)

    # 4. Inactive patient is blocked.
    test_patient.status = "inactive"
    await db_session.flush()
    for channel in ("email", "sms", "whatsapp"):
        blocked_inactive = await NotificationGateway.enqueue(
            db_session,
            test_clinic.id,
            "appointment_reminder",
            context={"patient_name": "Alex Example"},
            patient_id=test_patient.id,
            channels=[channel],
            force_send=True,
        )
        assert blocked_inactive is not None and blocked_inactive.status == "skipped"
    test_patient.status = "active"

    # 5. Missing contact address is blocked.
    test_patient.email = None
    test_patient.phone = None
    await db_session.flush()
    for channel in ("email", "sms", "whatsapp"):
        blocked_contact = await NotificationGateway.enqueue(
            db_session,
            test_clinic.id,
            "appointment_reminder",
            context={"patient_name": "Alex Example"},
            patient_id=test_patient.id,
            channels=[channel],
            force_send=True,
        )
        assert blocked_contact is not None and blocked_contact.status == "skipped"
    test_patient.email = SYNTHETIC_EMAIL
    test_patient.phone = SYNTHETIC_PHONE
    await db_session.commit()

    # 6. Address mismatch at dispatch skips queued message.
    queued = await NotificationGateway.enqueue(
        db_session,
        test_clinic.id,
        "appointment_reminder",
        context={"patient_name": "Alex Example"},
        patient_id=test_patient.id,
        channels=["email"],
        force_send=True,
    )
    assert queued is not None and queued.status == "queued"
    test_patient.email = "changed-synth@example.test"
    await db_session.commit()
    await NotificationGateway.dispatch_outbox(db_session)
    await db_session.refresh(queued)
    assert queued.status == "skipped"
    assert queued.error_message == "verified_consent_required"

    # 7. Second check before awaiting_manual catches a mid-send opt-out.
    async def disable_during_send(_db, _outbound):
        prefs_row = await NotificationService.get_patient_preferences(
            db_session, test_clinic.id, test_patient.id
        )
        assert prefs_row is not None
        prefs_row.whatsapp_enabled = False
        await db_session.commit()
        return AdapterResult(SendStatus.DEFERRED, wa_adapter.adapter_name, body_text="Draft")

    wa_adapter.send.side_effect = disable_during_send
    queued_wa = await NotificationGateway.enqueue(
        db_session,
        test_clinic.id,
        "appointment_reminder",
        context={"patient_name": "Alex Example"},
        patient_id=test_patient.id,
        channels=["whatsapp"],
        force_send=True,
    )
    assert queued_wa is not None and queued_wa.status == "queued"
    await db_session.commit()
    await NotificationGateway.dispatch_outbox(db_session)
    await db_session.refresh(queued_wa)
    assert queued_wa.status == "skipped"
    assert queued_wa.error_message == "whatsapp_consent_required"


@pytest.mark.asyncio
async def test_system_care_templates_and_contexts_exclude_clinical_fields(
    db_session, test_clinic, test_patient, stub_channels
):
    # 1. System email templates for care types never reference treatment_type or notes.
    templates_root = Path(__file__).resolve().parents[3] / "templates" / "email"
    checked = 0
    for path in sorted(templates_root.glob("*/appointment_*.html")):
        content = path.read_text(encoding="utf-8")
        assert "treatment_type" not in content, f"treatment_type found in {path}"
        assert "notes" not in content, f"notes found in {path}"
        checked += 1
    assert checked > 0

    # 2. Producers for all three care types omit treatment_type and notes even when present on Appointment.
    test_patient.email = SYNTHETIC_EMAIL
    test_patient.phone = SYNTHETIC_PHONE
    await _set_care_without_consent(db_session, test_clinic.id, True)
    prof_id = await db_session.scalar(
        select(ClinicMembership.user_id)
        .where(ClinicMembership.clinic_id == test_clinic.id)
        .limit(1)
    )
    assert prof_id is not None
    start = datetime.now(UTC) + timedelta(days=1)
    appointment = Appointment(
        id=uuid4(),
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        professional_id=prof_id,
        start_time=start,
        end_time=start + timedelta(minutes=30),
        status="scheduled",
        treatment_type="Synthetic root canal",
    )
    db_session.add(appointment)
    await db_session.flush()

    await NotificationHandlers.on_appointment_scheduled(
        {"clinic_id": str(test_clinic.id), "appointment_id": str(appointment.id)},
        db=db_session,
    )
    await NotificationHandlers.on_appointment_cancelled(
        {"clinic_id": str(test_clinic.id), "appointment_id": str(appointment.id)},
        db=db_session,
    )
    await enqueue_reminder(db_session, appointment, test_clinic, test_patient)

    rows = (
        await db_session.scalars(
            select(CommunicationMessage).where(
                CommunicationMessage.clinic_id == test_clinic.id,
                CommunicationMessage.patient_id == test_patient.id,
                CommunicationMessage.template_key.in_(CARE_NOTIFICATION_TYPES),
            )
        )
    ).all()
    assert {row.template_key for row in rows} == set(CARE_NOTIFICATION_TYPES)
    for row in rows:
        ctx = row.context_data or {}
        assert "treatment_type" not in ctx
        assert "notes" not in ctx

    for care_type in CARE_NOTIFICATION_TYPES:
        built = await build_manual_send_context(
            db_session,
            test_clinic.id,
            care_type,
            patient=test_patient,
            appointment_id=appointment.id,
        )
        assert "treatment_type" not in built.context
        assert "notes" not in built.context


@pytest.mark.asyncio
async def test_bulk_reminders_preview_honours_care_without_consent(
    db_session, test_clinic, test_patient, stub_channels
):
    test_patient.email = SYNTHETIC_EMAIL
    test_patient.phone = SYNTHETIC_PHONE
    await _make_enrolled_unsigned_prefs(db_session, test_patient)
    prof_id = await db_session.scalar(
        select(ClinicMembership.user_id)
        .where(ClinicMembership.clinic_id == test_clinic.id)
        .limit(1)
    )
    assert prof_id is not None
    start = datetime.now(UTC) + timedelta(days=1)
    appointment = Appointment(
        id=uuid4(),
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        professional_id=prof_id,
        start_time=start,
        end_time=start + timedelta(minutes=30),
        status="scheduled",
    )
    db_session.add(appointment)
    await db_session.flush()

    selection = bulk_reminders.ReminderSelection(appointment_ids=[appointment.id])
    before = await bulk_reminders.preview(db_session, test_clinic.id, selection)
    assert before.contacts[appointment.id].email is False
    assert before.contacts[appointment.id].whatsapp is False

    await _set_care_without_consent(db_session, test_clinic.id, True)
    after = await bulk_reminders.preview(db_session, test_clinic.id, selection)
    assert after.contacts[appointment.id].email is True
    assert after.contacts[appointment.id].whatsapp is True


@pytest.mark.asyncio
async def test_clinic_settings_endpoint_care_without_consent_default_update_and_403(
    client, db_session, auth_headers, test_clinic
):
    # Default is False.
    res = await client.get("/api/v1/notifications/settings", headers=auth_headers)
    assert res.status_code == 200, res.text
    assert res.json()["data"]["care_without_consent"] is False

    # Admin (notifications.settings.write) can enable and disable it.
    res_on = await client.put(
        "/api/v1/notifications/settings",
        json={"care_without_consent": True},
        headers=auth_headers,
    )
    assert res_on.status_code == 200, res_on.text
    assert res_on.json()["data"]["care_without_consent"] is True

    res_check = await client.get("/api/v1/notifications/settings", headers=auth_headers)
    assert res_check.status_code == 200
    assert res_check.json()["data"]["care_without_consent"] is True

    res_off = await client.put(
        "/api/v1/notifications/settings",
        json={"care_without_consent": False},
        headers=auth_headers,
    )
    assert res_off.status_code == 200
    assert res_off.json()["data"]["care_without_consent"] is False

    # User without notifications.settings.write receives 403.
    receptionist = User(
        id=uuid4(),
        email="reception-care-test@example.test",
        password_hash=hash_password("SyntheticPass123!"),
        first_name="Synthetic",
        last_name="Desk",
        is_active=True,
    )
    db_session.add(receptionist)
    db_session.add(
        ClinicMembership(
            id=uuid4(),
            user_id=receptionist.id,
            clinic_id=test_clinic.id,
            role="receptionist",
        )
    )
    await db_session.commit()

    token = create_access_token(receptionist.id, token_version=receptionist.token_version)
    desk_headers = {"Authorization": f"Bearer {token}", "X-Clinic-Id": str(test_clinic.id)}

    res_read = await client.get("/api/v1/notifications/settings", headers=desk_headers)
    assert res_read.status_code == 200
    res_forbidden = await client.put(
        "/api/v1/notifications/settings",
        json={"care_without_consent": True},
        headers=desk_headers,
    )
    assert res_forbidden.status_code == 403
