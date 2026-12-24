"""EvolutionWhatsappAdapter — delivers the WhatsApp channel through Evolution API.

Same rendering as the manual adapter (the text the gateway hands over,
rendered with Jinja), but the message goes out immediately from the
clinic's own WhatsApp number through the Evolution server.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID
from zoneinfo import ZoneInfo

import phonenumbers
from jinja2 import TemplateError
from sqlalchemy import select

from app.core.auth.models import Clinic
from app.core.pdf_locales import format_pdf_date
from app.modules.notifications.channels import (
    AdapterResult,
    Channel,
    OutboundMessage,
    SendStatus,
)
from app.modules.notifications.template_rendering import render_whatsapp_text, whatsapp_text_fits

from . import client
from .models import WhatsappEvolutionSettings
from .service import EvolutionService

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

ADAPTER_NAME = "whatsapp_evolution"


async def _active_settings(db: AsyncSession, clinic_id: UUID) -> WhatsappEvolutionSettings | None:
    return (
        await db.execute(
            select(WhatsappEvolutionSettings).where(
                WhatsappEvolutionSettings.clinic_id == clinic_id,
                WhatsappEvolutionSettings.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()


class EvolutionWhatsappAdapter:
    channel = Channel.WHATSAPP
    adapter_name = ADAPTER_NAME
    # Free text from the clinic's own number: no Meta-approved template needed.
    requires_provider_template = False
    requires_whatsapp_opt_in = False
    # WhatsApp Web session: free-form replies any time, not only within 24h of an inbound.
    session_window_free = True

    async def supports(self, db: AsyncSession, clinic_id: UUID) -> bool:
        return client.is_configured() and await _active_settings(db, clinic_id) is not None

    async def normalize_recipient(
        self, db: AsyncSession, clinic_id: UUID, address: str
    ) -> str | None:
        clinic = await db.get(Clinic, clinic_id)
        if clinic is None:
            return None
        # Local numbers resolve against the clinic's country; without one only
        # international (+CC) numbers parse, same as whatsapp_manual.
        region = (clinic.settings or {}).get("country")
        try:
            number = phonenumbers.parse(
                address, region.upper() if isinstance(region, str) else None
            )
        except phonenumbers.NumberParseException:
            return None
        if number.extension or not phonenumbers.is_valid_number(number):
            return None
        return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)

    async def send(self, db: AsyncSession, msg: OutboundMessage) -> AdapterResult:
        settings = await _active_settings(db, msg.clinic_id)
        if settings is None:
            return AdapterResult(
                status=SendStatus.FAILED,
                provider=self.adapter_name,
                error_message="whatsapp_evolution not connected",
            )
        try:
            text = msg.body_text or ""
            if not msg.metadata.get("literal_body"):
                context = dict(msg.context)
                raw_start = context.get("appointment_start_at")
                if isinstance(raw_start, str):
                    start = datetime.fromisoformat(raw_start)
                    clinic = await db.get(Clinic, msg.clinic_id)
                    if clinic and start.utcoffset() is not None:
                        local_start = start.astimezone(ZoneInfo(clinic.timezone))
                        context["appointment_date"] = format_pdf_date(local_start, msg.locale)
                        context["appointment_time"] = local_start.strftime("%H:%M")
                text = render_whatsapp_text(text, context)
        except (TemplateError, ValueError):
            return AdapterResult(
                SendStatus.SKIPPED, self.adapter_name, error_message="invalid_whatsapp_template"
            )
        text = text.strip()
        if not whatsapp_text_fits(text):
            return AdapterResult(
                SendStatus.SKIPPED, self.adapter_name, error_message="no_whatsapp_text"
            )

        try:
            message_id = await EvolutionService.send_text(settings, msg.to_address, text)
        except client.EvolutionError as exc:
            settings.last_error = str(exc)[:500]
            await db.flush()
            return AdapterResult(
                status=SendStatus.FAILED,
                provider=self.adapter_name,
                error_message=str(exc)[:500],
            )
        settings.last_delivery_at = datetime.now(UTC)
        settings.last_error = None
        await db.flush()
        return AdapterResult(
            status=SendStatus.SENT,
            provider=self.adapter_name,
            provider_message_id=message_id,
            body_text=text,
        )
