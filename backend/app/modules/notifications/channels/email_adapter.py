"""Built-in email adapter.

Thin wrapper over the existing ``app.core.email.email_service`` — no SMTP
logic moves here; per-clinic provider resolution stays in
``email_service.create_provider_for_clinic``. This makes email "just
another channel" behind :class:`ChannelAdapter` with no behavioural change.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING
from uuid import UUID

from app.core.email.providers.base import EmailStatus
from app.core.email.service import email_service

from .base import AdapterResult, Channel, OutboundMessage, SendStatus

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

_STATUS_MAP = {
    EmailStatus.SUCCESS: SendStatus.SENT,
    EmailStatus.FAILED: SendStatus.FAILED,
    EmailStatus.SKIPPED: SendStatus.SKIPPED,
}


class EmailAdapter:
    """Delivers the ``email`` channel via the core email service."""

    channel = Channel.EMAIL
    adapter_name = "email"

    async def supports(self, db: AsyncSession, clinic_id: UUID) -> bool:
        # ponytail: email is always a viable fallback — a global provider
        # exists even without per-clinic SMTP. Clinic enable/disable is
        # governed by clinic_notification_settings + email_enabled, not here.
        return True

    async def send(self, db: AsyncSession, msg: OutboundMessage) -> AdapterResult:
        from ..appointment_calendar import prepare_calendar
        from ..documents import pdf_attachment
        from ..manage_links import prepare_manage_links

        attachments = []
        if pdf_id := msg.metadata.get("pdf_id"):
            try:
                async with db.begin_nested():
                    attachment = await pdf_attachment(db, msg, pdf_id)
            except Exception:
                # A renderer error can contain document data. Store a safe
                # retry reason and never deliver the body on its own.
                return AdapterResult(
                    SendStatus.FAILED, self.adapter_name, error_message="pdf_generation_failed"
                )
            if attachment is None:
                return AdapterResult(
                    SendStatus.SKIPPED, self.adapter_name, error_message="document_unavailable"
                )
            attachments.append(attachment)

        context = dict(msg.context)
        try:
            # Savepoint: a database error while preparing the calendar must not
            # leave the delivery transaction aborted for the email send below.
            async with db.begin_nested():
                event = await prepare_calendar(
                    db, msg.clinic_id, msg.patient_id, msg.template_key, msg.locale, context
                )
            if event:
                attachments.append(
                    {
                        "filename": event.filename,
                        "content": event.content.encode("utf-8"),
                        "mime_type": f"text/calendar; method={event.method}; charset=utf-8",
                    }
                )
        except Exception:
            logger.exception(
                "Could not build the appointment calendar attachment (clinic=%s, template=%s)",
                msg.clinic_id,
                msg.template_key,
            )
            # Belt and braces: prepare_calendar already drops a caller-supplied link
            # first, but a failure after it sets its own must not reach the email.
            context.pop("calendar_google_url", None)
        try:
            # Own savepoint, same reason: the email matters more than its links.
            async with db.begin_nested():
                await prepare_manage_links(
                    db, msg.clinic_id, msg.patient_id, msg.template_key, context
                )
        except Exception:
            logger.exception(
                "Could not build the appointment manage links (clinic=%s, template=%s)",
                msg.clinic_id,
                msg.template_key,
            )
        result = await email_service.send_templated(
            attachments=attachments,
            to_email=msg.to_address,
            template_key=msg.template_key,
            context=context,
            # None: the service uses the file template's localized title (#1204).
            subject=msg.subject,
            locale=msg.locale,
            to_name=msg.to_name,
            template_html=msg.body_html,
            wrap_custom_html=True,
            template_text=msg.body_text,
            db=db,
            clinic_id=msg.clinic_id,
        )
        return AdapterResult(
            status=_STATUS_MAP.get(result.status, SendStatus.FAILED),
            provider=result.provider,
            provider_message_id=result.message_id,
            error_message=result.error_message,
            sent_at=result.sent_at,
        )
