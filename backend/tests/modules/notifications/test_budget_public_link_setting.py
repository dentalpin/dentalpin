"""Clinic setting ``settings.budget_public_link.enabled`` (#1716).

Default is on (official behaviour): quote emails keep the online button in all
13 locales alongside the PDF attachment, quote reminders keep the link, and
WhatsApp drafts (custom or default) receive the real ``public_url``.

When disabled, a single policy helper blanks ``public_url`` across quote
sends, reminders, manual WhatsApp drafts, retries and message-detail rerenders.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.email.providers.base import EmailMessage, EmailResult, EmailStatus
from app.core.email.service import TEMPLATES_DIR, email_service
from app.modules.budget.models import Budget
from app.modules.notifications.channels import Channel, channel_registry
from app.modules.notifications.gateway import NotificationGateway
from app.modules.notifications.handlers import NotificationHandlers
from app.modules.notifications.message_detail import get_message_detail
from app.modules.notifications.models import (
    ClinicChannelSettings,
    CommunicationMessage,
    NotificationPreference,
    NotificationTemplate,
)
from app.modules.notifications.service import NotificationService
from app.modules.notifications.template_editor import TemplateEditor
from app.modules.patients.models import Patient
from app.modules.whatsapp_manual.adapter import ADAPTER_NAME, ManualWhatsAppAdapter

LOCALES = sorted(
    p.name for p in TEMPLATES_DIR.iterdir() if p.is_dir() and (p / "budget_sent.html").exists()
)


async def _world(db: AsyncSession, locale: str = "es") -> tuple[Clinic, Patient, Budget]:
    user = User(
        email=f"bpl-{uuid4().hex[:8]}@example.invalid",
        password_hash="x",
        first_name="Doc",
        last_name="Synthetic",
    )
    clinic = Clinic(
        id=uuid4(),
        name="Clínica Sintética",
        tax_id="B00000000",
        currency="EUR",
        address={"street": "Calle Ficticia 1", "city": "Madrid"},
        settings={"communication_language": locale, "country": "ES"},
    )
    db.add_all([user, clinic])
    await db.flush()
    db.add(ClinicMembership(user_id=user.id, clinic_id=clinic.id, role="admin"))

    patient = Patient(
        id=uuid4(),
        clinic_id=clinic.id,
        first_name="Paciente",
        last_name="Prueba",
        email=f"patient-{uuid4().hex[:8]}@example.invalid",
        phone="+34612345678",
        status="active",
    )
    db.add(patient)
    await db.flush()

    budget = Budget(
        id=uuid4(),
        clinic_id=clinic.id,
        patient_id=patient.id,
        budget_number=f"SYN-{uuid4().hex[:6]}",
        status="sent",
        valid_from=date(2026, 11, 2),
        valid_until=date(2026, 12, 2),
        subtotal=Decimal("200.00"),
        total=Decimal("200.00"),
        created_by=user.id,
        public_token=uuid4(),
    )
    db.add(budget)
    await db.commit()
    return clinic, patient, budget


def _capture_email(monkeypatch) -> list[EmailMessage]:
    sent: list[EmailMessage] = []

    async def capture(message: EmailMessage, **kwargs):
        sent.append(message)
        return EmailResult(status=EmailStatus.SUCCESS, provider="test")

    monkeypatch.setattr(email_service, "send", capture)
    return sent


async def _enable_manual_whatsapp(db: AsyncSession, clinic: Clinic, patient: Patient) -> None:
    if channel_registry.get_by_name(ADAPTER_NAME) is None:
        channel_registry.register(ManualWhatsAppAdapter())
    db.add(
        ClinicChannelSettings(
            clinic_id=clinic.id,
            channel="whatsapp",
            adapter_name=ADAPTER_NAME,
            is_enabled=True,
        )
    )
    db.add(
        NotificationPreference(
            clinic_id=clinic.id,
            patient_id=patient.id,
            whatsapp_enabled=True,
            whatsapp_opt_in_at=datetime.now(UTC) - timedelta(days=1),
        )
    )
    await db.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize("locale", LOCALES)
async def test_default_on_delivers_pdf_and_button_in_every_locale(
    db_session: AsyncSession, monkeypatch, locale: str
) -> None:
    """Default (key absent): all 13 locales deliver the PDF and the online button."""
    clinic, _patient, budget = await _world(db_session, locale=locale)
    sent = _capture_email(monkeypatch)

    await NotificationHandlers.on_budget_sent(
        {"clinic_id": str(clinic.id), "budget_id": str(budget.id), "send_method": "email"},
        db=db_session,
    )
    await NotificationGateway.dispatch_outbox(db_session)

    (message,) = sent
    (attachment,) = message.attachments
    assert attachment["mime_type"] == "application/pdf"
    assert attachment["content"].startswith(b"%PDF-")
    assert f'/p/budget/{budget.public_token}"' in message.body_html


@pytest.mark.asyncio
async def test_disabled_blanks_public_url_in_email_custom_template_and_reminder(
    db_session: AsyncSession, monkeypatch
) -> None:
    """With budget_public_link disabled, quote email, custom template and reminder omit the link."""
    clinic, _patient, budget = await _world(db_session, locale="es")
    await NotificationService.update_clinic_settings(
        db_session, clinic.id, {"settings": {"budget_public_link": {"enabled": False}}}
    )
    sent = _capture_email(monkeypatch)

    # 1. Bundled system budget_sent template: PDF kept, button omitted.
    await NotificationHandlers.on_budget_sent(
        {"clinic_id": str(clinic.id), "budget_id": str(budget.id), "send_method": "email"},
        db=db_session,
    )
    await NotificationGateway.dispatch_outbox(db_session)
    assert len(sent) == 1
    assert sent[0].attachments[0]["content"].startswith(b"%PDF-")
    assert "/p/budget/" not in sent[0].body_html
    assert 'href=""' not in sent[0].body_html

    # 2. Custom clinic email template that interpolates {{ public_url }} directly.
    db_session.add(
        NotificationTemplate(
            clinic_id=clinic.id,
            channel="email",
            template_key="budget_sent",
            locale="es",
            subject="Presupuesto {{ budget_number }}",
            body_html="<p>Enlace: {{ public_url }}</p>",
        )
    )
    await db_session.commit()
    await NotificationHandlers.on_budget_sent(
        {"clinic_id": str(clinic.id), "budget_id": str(budget.id), "send_method": "email"},
        db=db_session,
    )
    await NotificationGateway.dispatch_outbox(db_session)
    assert len(sent) == 2
    assert "/p/budget/" not in sent[1].body_html

    # 3. Quote reminder email.
    await NotificationHandlers.on_budget_reminder_sent(
        {"clinic_id": str(clinic.id), "budget_id": str(budget.id), "milestone_days": 7},
        db=db_session,
    )
    await NotificationGateway.dispatch_outbox(db_session)
    assert len(sent) == 3
    assert "/p/budget/" not in sent[2].body_html
    assert 'href=""' not in sent[2].body_html


@pytest.mark.asyncio
async def test_retry_after_disabling_setting_omits_link(
    db_session: AsyncSession, monkeypatch
) -> None:
    """A quote email queued while enabled must drop the link if retried after disabling."""
    clinic, _patient, budget = await _world(db_session, locale="es")
    sent = _capture_email(monkeypatch)

    await NotificationHandlers.on_budget_sent(
        {"clinic_id": str(clinic.id), "budget_id": str(budget.id), "send_method": "email"},
        db=db_session,
    )
    row = await db_session.scalar(
        select(CommunicationMessage).where(
            CommunicationMessage.clinic_id == clinic.id,
            CommunicationMessage.template_key == "budget_sent",
        )
    )
    assert row is not None
    assert f"/p/budget/{budget.public_token}" in row.context_data["public_url"]

    # First delivery fails transiently.
    with monkeypatch.context() as transient:
        transient.setattr(
            "app.modules.notifications.documents.pdf_attachment",
            AsyncMock(side_effect=RuntimeError("transient pdf error")),
        )
        await NotificationGateway.dispatch_outbox(db_session)
    await db_session.refresh(row)
    assert row.status == "failed"

    # Clinic disables online quote links before the retry runs.
    await NotificationService.update_clinic_settings(
        db_session, clinic.id, {"settings": {"budget_public_link": {"enabled": False}}}
    )
    row.next_attempt_at = None
    await db_session.commit()

    await NotificationGateway.dispatch_outbox(db_session)
    await db_session.refresh(row)
    assert row.status == "sent"
    (message,) = sent
    assert message.attachments[0]["content"].startswith(b"%PDF-")
    assert "/p/budget/" not in message.body_html

    # Message detail rerender stays in lockstep with dispatch.
    detail = await get_message_detail(db_session, clinic.id, row.id)
    assert detail is not None and detail.content is not None
    assert "/p/budget/" not in (detail.content.html or "")


@pytest.mark.asyncio
@pytest.mark.parametrize("has_custom_template", [False, True])
@pytest.mark.parametrize("enabled", [True, False])
async def test_manual_whatsapp_budget_sent_respects_setting(
    db_session: AsyncSession, has_custom_template: bool, enabled: bool
) -> None:
    """Manual WhatsApp drafts pass real public_url when on and omit it when off."""
    clinic, patient, budget = await _world(db_session, locale="es")
    await _enable_manual_whatsapp(db_session, clinic, patient)
    if not enabled:
        await NotificationService.update_clinic_settings(
            db_session, clinic.id, {"settings": {"budget_public_link": {"enabled": False}}}
        )
    if has_custom_template:
        db_session.add(
            NotificationTemplate(
                clinic_id=clinic.id,
                channel="whatsapp",
                template_key="budget_sent",
                locale="es",
                body_text="Presupuesto {{ budget_number }} {{ public_url }}",
            )
        )
        await db_session.commit()

    await NotificationHandlers.on_budget_sent(
        {"clinic_id": str(clinic.id), "budget_id": str(budget.id), "send_method": "whatsapp"},
        db=db_session,
    )
    await NotificationGateway.dispatch_outbox(db_session)

    msg = await db_session.scalar(
        select(CommunicationMessage).where(
            CommunicationMessage.clinic_id == clinic.id,
            CommunicationMessage.template_key == "budget_sent",
            CommunicationMessage.channel == "whatsapp",
        )
    )
    assert msg is not None
    assert msg.status == "awaiting_manual"
    assert msg.body_text
    if enabled:
        assert f"/p/budget/{budget.public_token}" in msg.body_text
    else:
        assert "/p/budget/" not in msg.body_text


@pytest.mark.asyncio
async def test_manual_whatsapp_budget_reminder_and_editor_default(
    db_session: AsyncSession,
) -> None:
    """TemplateEditor default for budget_sent includes public_url; disabled blanks reminders too."""
    clinic, patient, budget = await _world(db_session, locale="es")
    await _enable_manual_whatsapp(db_session, clinic, patient)

    editor = TemplateEditor(db_session, clinic, "budget_sent", "es", Channel.WHATSAPP)
    default_copy = await editor._whatsapp_default()
    assert default_copy is not None and "public_url" in (default_copy.body_text or "")

    db_session.add(
        NotificationTemplate(
            clinic_id=clinic.id,
            channel="whatsapp",
            template_key="budget_reminder",
            locale="es",
            body_text="Recordatorio {{ budget_number }} {{ public_url }}",
        )
    )
    await NotificationService.update_clinic_settings(
        db_session,
        clinic.id,
        {
            "preferred_channel": "whatsapp",
            "settings": {"budget_public_link": {"enabled": False}},
        },
    )
    await NotificationHandlers.on_budget_reminder_sent(
        {"clinic_id": str(clinic.id), "budget_id": str(budget.id), "milestone_days": 7},
        db=db_session,
    )
    await NotificationGateway.dispatch_outbox(db_session)

    msg = await db_session.scalar(
        select(CommunicationMessage).where(
            CommunicationMessage.clinic_id == clinic.id,
            CommunicationMessage.template_key == "budget_reminder",
            CommunicationMessage.channel == "whatsapp",
        )
    )
    assert msg is not None
    assert msg.status == "awaiting_manual"
    assert msg.body_text and "/p/budget/" not in msg.body_text


@pytest.mark.asyncio
async def test_manual_whatsapp_retry_after_disabling_omits_link(
    db_session: AsyncSession, monkeypatch
) -> None:
    """A manual WhatsApp quote draft queued while enabled drops the link on retry once disabled."""
    clinic, patient, budget = await _world(db_session, locale="es")
    clinic_id = clinic.id
    await _enable_manual_whatsapp(db_session, clinic, patient)

    await NotificationHandlers.on_budget_sent(
        {"clinic_id": str(clinic_id), "budget_id": str(budget.id), "send_method": "whatsapp"},
        db=db_session,
    )
    row = await db_session.scalar(
        select(CommunicationMessage).where(
            CommunicationMessage.clinic_id == clinic_id,
            CommunicationMessage.template_key == "budget_sent",
            CommunicationMessage.channel == "whatsapp",
        )
    )
    assert row is not None
    assert f"/p/budget/{budget.public_token}" in row.context_data["public_url"]

    # First attempt fails transiently before the draft text is finalized.
    adapter = channel_registry.get_by_name(ADAPTER_NAME)
    with monkeypatch.context() as transient:
        transient.setattr(adapter, "send", AsyncMock(side_effect=RuntimeError("transient error")))
        await NotificationGateway.dispatch_outbox(db_session)
    await db_session.refresh(row)
    assert row.status == "failed"

    # Clinic disables online quote links before the retry runs.
    await NotificationService.update_clinic_settings(
        db_session, clinic_id, {"settings": {"budget_public_link": {"enabled": False}}}
    )
    row.next_attempt_at = None
    await db_session.commit()

    await NotificationGateway.dispatch_outbox(db_session)
    await db_session.refresh(row)
    assert row.status == "awaiting_manual"
    assert row.body_text and "/p/budget/" not in row.body_text


@pytest.mark.asyncio
async def test_settings_api_persists_budget_public_link_without_migration(
    client, auth_headers, test_clinic
) -> None:
    """PUT /api/v1/notifications/settings stores settings.budget_public_link.enabled cleanly."""
    put_off = await client.put(
        "/api/v1/notifications/settings",
        headers=auth_headers,
        json={"settings": {"budget_public_link": {"enabled": False}}},
    )
    assert put_off.status_code == 200, put_off.text
    assert put_off.json()["data"]["settings"]["budget_public_link"]["enabled"] is False

    bad = await client.put(
        "/api/v1/notifications/settings",
        headers=auth_headers,
        json={"settings": {"budget_public_link": {"enabled": "no"}}},
    )
    assert bad.status_code == 422

    put_on = await client.put(
        "/api/v1/notifications/settings",
        headers=auth_headers,
        json={"settings": {"budget_public_link": {"enabled": True}}},
    )
    assert put_on.status_code == 200
    assert put_on.json()["data"]["settings"]["budget_public_link"]["enabled"] is True
