"""Read-only detail view of one communication message (#1611).

Staff open an entry of the patient timeline and see what was sent. The row
keeps literal text only for session/inbound messages and deferred drafts; a
template send is rendered at dispatch and nothing else is stored. Rather than
snapshotting every send, the template is rendered again from the stored
context with the renderer dispatch uses, and the result is flagged
``rerendered`` so the UI can say it may differ from what the patient received
(the template, or the clinic branding, may have changed since).
"""

from __future__ import annotations

from uuid import UUID

from jinja2 import TemplateError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import ClinicBranding, User
from app.core.email import email_service
from app.core.email.branding import apply_branding

from .channels import Channel
from .gateway import METADATA_ONLY_KEYS
from .models import CommunicationMessage
from .schemas import MessageContent, MessageDetailResponse
from .service import NotificationService, apply_budget_public_link_policy
from .template_rendering import render_whatsapp_text, with_address_line

# Stable codes the UI translates (``notifications.messageDetail.reasons.*``).
REASON_CONTEXT_UNAVAILABLE = "context_unavailable"
REASON_TEMPLATE_NOT_FOUND = "template_not_found"
REASON_RENDER_FAILED = "render_failed"


def _locale_of(msg: CommunicationMessage) -> str:
    return (msg.context_data or {}).get("locale") or "es"


async def _render_email(
    db: AsyncSession, msg: CommunicationMessage
) -> tuple[MessageContent | None, str | None, str | None]:
    """Mirror ``EmailAdapter.send``: clinic/system row first, then the file template."""
    locale = _locale_of(msg)
    template = await NotificationService.get_template(
        db, msg.clinic_id, msg.template_key, locale, channel=Channel.EMAIL.value
    )
    context = await apply_budget_public_link_policy(
        db, msg.clinic_id, msg.template_key, dict(msg.context_data or {})
    )
    try:
        rendered = email_service.render_templated(
            template_key=msg.template_key,
            context=context,
            subject=template.subject if template else msg.subject,
            locale=locale,
            template_html=template.body_html if template else None,
            template_text=template.body_text if template else None,
            wrap_custom_html=True,
        )
    except (TemplateError, RuntimeError):
        return None, None, REASON_RENDER_FAILED
    if rendered is None:
        return None, None, REASON_TEMPLATE_NOT_FOUND
    brand = await db.get(ClinicBranding, msg.clinic_id)
    html = apply_branding(rendered.html, brand, preview=True).html
    return (
        MessageContent(kind="email", html=html, text=rendered.text, rerendered=True),
        rendered.subject,
        None,
    )


async def _render_text(
    db: AsyncSession, msg: CommunicationMessage
) -> tuple[MessageContent | None, str | None]:
    """Non-email channels render the template's plain text, as the WhatsApp tray does."""
    template = await NotificationService.get_template(
        db, msg.clinic_id, msg.template_key, _locale_of(msg), channel=msg.channel
    )
    if template is None or not template.body_text:
        return None, REASON_TEMPLATE_NOT_FOUND
    context = await apply_budget_public_link_policy(
        db, msg.clinic_id, msg.template_key, dict(msg.context_data or {})
    )
    try:
        text = render_whatsapp_text(template.body_text, with_address_line(context))
    except TemplateError:
        return None, REASON_RENDER_FAILED
    return MessageContent(kind="text", text=text, rerendered=True), None


# Metadata-only keys that can exist in ``context_data`` without template variables.
_METADATA_ONLY_KEYS = METADATA_ONLY_KEYS


def _has_template_context(context_data: dict | None) -> bool:
    if context_data is None:
        return False
    if not context_data:
        return True
    return any(key not in _METADATA_ONLY_KEYS for key in context_data)


async def get_message_detail(
    db: AsyncSession, clinic_id: UUID, message_id: UUID
) -> MessageDetailResponse | None:
    """Detail of one message of this clinic, ``None`` when it is not the clinic's."""
    msg = (
        await db.execute(
            select(CommunicationMessage).where(
                CommunicationMessage.id == message_id,
                CommunicationMessage.clinic_id == clinic_id,
            )
        )
    ).scalar_one_or_none()
    if msg is None:
        return None

    subject = msg.subject
    content: MessageContent | None = None
    reason: str | None = None
    if msg.body_text:
        # Literal copy: inbound, session, or a deferred draft's exact text.
        content = MessageContent(kind="text", text=msg.body_text, rerendered=False)
    elif not _has_template_context(msg.context_data):
        # Erasure clears the context (and the text); skip rows only store
        # diagnostic metadata, not template variables.
        reason = REASON_CONTEXT_UNAVAILABLE
    elif msg.message_kind != "template" or msg.direction != "outbound":
        reason = REASON_CONTEXT_UNAVAILABLE
    elif msg.channel == Channel.EMAIL.value:
        content, rendered_subject, reason = await _render_email(db, msg)
        subject = subject or rendered_subject
    else:
        content, reason = await _render_text(db, msg)

    triggered_by_user_name = None
    if msg.triggered_by_user_id is not None:
        user = await db.get(User, msg.triggered_by_user_id)
        triggered_by_user_name = user.full_name if user else None

    from .message_logs import effective_skip_reason

    return MessageDetailResponse(
        id=msg.id,
        channel=msg.channel,
        direction=msg.direction,
        message_kind=msg.message_kind,
        recipient=msg.to_address,
        patient_id=msg.patient_id,
        template_key=msg.template_key,
        subject=subject,
        status=msg.status,
        status_reason=effective_skip_reason(msg),
        error_message=msg.error_message if msg.status != "skipped" else None,
        attempts=msg.attempts,
        max_attempts=msg.max_attempts,
        next_attempt_at=msg.next_attempt_at,
        provider=msg.provider,
        provider_message_id=msg.provider_message_id,
        sent_manually=msg.sent_manually,
        created_at=msg.created_at,
        sent_at=msg.sent_at,
        delivered_at=msg.delivered_at,
        read_at=msg.read_at,
        triggered_by_event=msg.triggered_by_event,
        triggered_by_user_name=triggered_by_user_name,
        content=content,
        content_unavailable_reason=reason,
    )
