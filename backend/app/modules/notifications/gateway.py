"""Multi-channel notification gateway: consent gate, channel resolution,
outbox enqueue, and the dispatch loop.

Our communications logic lives here; adapters (email, whatsapp_kapso, …) only
put a rendered message on the wire. ``enqueue`` never touches the network — it
persists a ``queued`` row and returns; the scheduled ``dispatch_outbox`` job
sends with retry/backoff.
"""

import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import EventType, event_bus

from .channels import Channel, ChannelAdapter, OutboundMessage, SendStatus, channel_registry
from .models import ClinicChannelSettings, CommunicationMessage, NotificationTemplate
from .service import (
    NotificationService,
    apply_budget_public_link_policy,
    is_care_type,
    resolve_communication_locale,
)
from .template_rendering import with_address_line

logger = logging.getLogger(__name__)

_BACKOFF_CAP_SECONDS = 3600
_DISPATCH_BATCH = 50
_SESSION_WINDOW = timedelta(hours=24)
# A row still ``sending`` after this long was interrupted mid-send (restart,
# deploy, killed worker): the adapter calls time out after 10-30 s. Kept long
# so a slow send that did go out is rarely sent again (see CLAUDE.md).
STALE_SENDING_AFTER = timedelta(minutes=30)
# Stuck longer than this (e.g. since before the reaper existed), a row is
# failed for good instead of retried: a reminder must not go out after its
# appointment, nor a webhook be replayed a day late.
RETRY_STUCK_SENDING_WITHIN = timedelta(hours=24)
# Internal audit/diagnostic keys stored inside ``CommunicationMessage.context_data``
# that must never be forwarded to channel adapters or treated as template variables.
METADATA_ONLY_KEYS = frozenset({"skip_detail", "channel_reasons", "_manual_actions"})


def _backoff_seconds(attempts: int) -> int:
    """Exponential backoff with cap: 1m, 2m, 4m, … ≤ 1h."""
    return min(60 * (2 ** max(0, attempts - 1)), _BACKOFF_CAP_SECONDS)


def _session_window_open(prefs) -> bool:
    """True when the patient's 24h free-form session window is still open
    (i.e. they sent us an inbound message less than 24h ago)."""
    last = getattr(prefs, "last_inbound_at", None) if prefs is not None else None
    if last is None:
        return False
    if last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    return datetime.now(UTC) - last < _SESSION_WINDOW


def _sanitize(context: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in context.items() if k not in ("password", "token")}


# Messages about an upcoming visit. Once the visit is cancelled or marked
# no-show, a copy still waiting in the outbox (never tried, or failed and
# awaiting retry) must not go out after the cancellation notice (#1529).
# Nor once the visit has started or is under way / done (#1656).
_UPCOMING_VISIT_TEMPLATES = frozenset({"appointment_confirmation", "appointment_reminder"})
_ENDED_APPOINTMENT_STATUSES = frozenset({"cancelled", "no_show"})
_STARTED_APPOINTMENT_STATUSES = frozenset({"checked_in", "in_treatment", "completed"})


async def _visit_skip_reason(db: AsyncSession, msg: CommunicationMessage) -> str | None:
    """Skip code when ``msg`` announces a visit that is no longer upcoming.

    ``appointment_inactive``: the appointment is cancelled or no-show.
    ``appointment_started``: its start time has passed, or it is checked in,
    in treatment or completed.
    """
    if msg.template_key not in _UPCOMING_VISIT_TEMPLATES:
        return None
    try:
        appointment_id = UUID(str((msg.context_data or {}).get("appointment_id")))
    except ValueError:
        return None
    # Lazy import, as in handlers.py / tasks.py: agenda is a manifest dependency.
    from app.modules.agenda.models import Appointment

    row = (
        await db.execute(
            select(Appointment.status, Appointment.start_time).where(
                Appointment.clinic_id == msg.clinic_id, Appointment.id == appointment_id
            )
        )
    ).first()
    if row is None:
        return None
    status, start_time = row
    if status in _ENDED_APPOINTMENT_STATUSES:
        return "appointment_inactive"
    if status in _STARTED_APPOINTMENT_STATUSES or start_time <= datetime.now(UTC):
        return "appointment_started"
    return None


def _approved_provider_template(template: NotificationTemplate | None) -> str | None:
    if template and template.provider_template_status == "approved":
        return template.provider_template_name or None
    return None


class NotificationGateway:
    """Owns enqueue + dispatch for every channel."""

    # ------------------------------------------------------------------ enqueue
    @staticmethod
    async def enqueue(
        db: AsyncSession,
        clinic_id: UUID,
        notification_type: str,
        *,
        context: dict[str, Any],
        patient_id: UUID | None = None,
        to_address: str | None = None,
        channels: list[str] | None = None,
        force_send: bool = False,
        message_kind: str | None = None,
        body_text: str | None = None,
        triggered_by_event: str | None = None,
        triggered_by_user_id: UUID | None = None,
        dedup_key: str | None = None,
    ) -> CommunicationMessage | None:
        """Queue a notification for delivery.

        Returns the queued ``CommunicationMessage`` (status ``queued`` or
        ``skipped``), or ``None`` when a row with the same ``dedup_key``
        already exists (idempotent no-op).
        """
        # Idempotency: never double-enqueue the same logical message.
        if dedup_key:
            existing = await db.execute(
                select(CommunicationMessage.id).where(
                    CommunicationMessage.clinic_id == clinic_id,
                    CommunicationMessage.dedup_key == dedup_key,
                )
            )
            if existing.first():
                return None

        patient = await NotificationGateway._load_patient(db, clinic_id, patient_id)

        # Consent: do_not_contact is a hard block on every channel, even when
        # force_send is set (manual sends / agent tool never override it).
        if patient is not None and patient.do_not_contact:
            return await NotificationGateway._skip(
                db,
                clinic_id,
                notification_type,
                patient_id,
                to_address or (patient.email or ""),
                "do_not_contact",
                triggered_by_event,
                triggered_by_user_id,
                dedup_key=dedup_key,
            )

        # A per-type opt-out is the patient's own record, so like
        # do_not_contact and the channel toggles it holds under force_send:
        # the reminder cron and staff sends both set it (#683). force_send
        # only bypasses the clinic's enable / auto_send gate below.
        prefs = (
            await NotificationService.get_patient_preferences(db, clinic_id, patient_id)
            if patient_id
            else None
        )
        if NotificationService.opted_out_of_type(prefs, notification_type):
            return await NotificationGateway._skip(
                db,
                clinic_id,
                notification_type,
                patient_id,
                to_address or (patient.email if patient else "") or "",
                f"patient_opted_out_of_{notification_type}",
                triggered_by_event,
                triggered_by_user_id,
                dedup_key=dedup_key,
            )

        # Clinic-level enable / auto_send + per-patient per-type opt-in.
        if not force_send:
            should, reason = await NotificationService.should_send_notification(
                db, clinic_id, notification_type, patient_id
            )
            if not should:
                return await NotificationGateway._skip(
                    db,
                    clinic_id,
                    notification_type,
                    patient_id,
                    to_address or (patient.email if patient else "") or "",
                    reason,
                    triggered_by_event,
                    triggered_by_user_id,
                    dedup_key=dedup_key,
                )

        # Locale: clinic default → patient preference override.
        locale = await resolve_communication_locale(db, clinic_id, prefs)

        # Read clinic care-without-consent setting once per enqueue.
        care_without_consent = False
        if message_kind != "session" and is_care_type(notification_type):
            clinic_settings = await NotificationService.get_clinic_settings(db, clinic_id)
            care_without_consent = bool(clinic_settings and clinic_settings.care_without_consent)

        # Channel resolution: first viable channel from the ordered list.
        requested = channels or await NotificationGateway._clinic_channels(db, clinic_id)
        resolved, channel_reasons = await NotificationGateway._resolve_channel_with_reasons(
            db,
            clinic_id,
            notification_type,
            patient,
            prefs,
            locale,
            requested,
            to_address,
            message_kind,
            care_without_consent=care_without_consent,
        )
        if resolved is None:
            skip_detail = next(
                (channel_reasons[name] for name in requested if name in channel_reasons),
                "no_viable_channel",
            )
            return await NotificationGateway._skip(
                db,
                clinic_id,
                notification_type,
                patient_id,
                to_address or (patient.email if patient else "") or "",
                "no_viable_channel",
                triggered_by_event,
                triggered_by_user_id,
                dedup_key=dedup_key,
                context_data={
                    "skip_detail": skip_detail,
                    "channel_reasons": channel_reasons,
                },
            )
        channel, addr, resolved_kind = resolved

        # Per-clinic SMS cost guard (flat-rate transports are uncapped). An
        # exhausted cap behaves like an unreachable channel: the remaining
        # channels in the order still get their turn (fallback), and only
        # when none is viable is the skip labelled ``sms_rate_limited``.
        if channel == Channel.SMS and not await NotificationGateway._sms_within_limit(
            db, clinic_id
        ):
            rest = requested[requested.index(Channel.SMS.value) + 1 :]
            resolved = (
                await NotificationGateway._resolve_channel(
                    db,
                    clinic_id,
                    notification_type,
                    patient,
                    prefs,
                    locale,
                    rest,
                    to_address,
                    message_kind,
                    care_without_consent=care_without_consent,
                )
                if rest
                else None
            )
            if resolved is None:
                return await NotificationGateway._skip(
                    db,
                    clinic_id,
                    notification_type,
                    patient_id,
                    addr,
                    "sms_rate_limited",
                    triggered_by_event,
                    triggered_by_user_id,
                    dedup_key=dedup_key,
                )
            channel, addr, resolved_kind = resolved

        # Template bodies are rendered at dispatch.
        subject = None
        if resolved_kind == "template":
            template = await NotificationService.get_template(
                db, clinic_id, notification_type, locale, channel=channel.value
            )
            subject = template.subject if template else None

        context = await apply_budget_public_link_policy(db, clinic_id, notification_type, context)

        msg = CommunicationMessage(
            clinic_id=clinic_id,
            channel=channel.value,
            to_address=addr,
            patient_id=patient_id,
            template_key=notification_type,
            message_kind=resolved_kind,
            subject=subject,
            body_text=body_text,
            status="queued",
            # stash the resolved locale so dispatch renders in the right language
            context_data=_sanitize({**context, "locale": locale}),
            triggered_by_event=triggered_by_event,
            triggered_by_user_id=triggered_by_user_id,
            dedup_key=dedup_key,
            next_attempt_at=datetime.now(UTC),
        )
        db.add(msg)
        # Flush, don't commit: whoever owns the session decides when the
        # message becomes real. In a request that is ``get_db``; for a
        # transactional event handler it is the publisher, so a rolled-back
        # request queues nothing (ADR 0019). The scheduler jobs that own
        # their session commit explicitly.
        await db.flush()
        await NotificationGateway._publish(msg, EventType.NOTIFICATION_QUEUED)
        return msg

    # ------------------------------------------------------------------ dispatch
    @staticmethod
    async def dispatch_outbox(db: AsyncSession, limit: int = _DISPATCH_BATCH) -> int:
        """Send a batch of due queued/failed messages. Returns count attempted.

        The batch and each row (re-read in ``_dispatch_one``) are locked
        ``FOR UPDATE SKIP LOCKED`` so concurrent dispatch
        ticks never grab the same message. Per-row exceptions are isolated.
        """
        now = datetime.now(UTC)
        rows = (
            (
                await db.execute(
                    select(CommunicationMessage)
                    .where(
                        CommunicationMessage.status.in_(("queued", "failed")),
                        CommunicationMessage.attempts < CommunicationMessage.max_attempts,
                        (CommunicationMessage.next_attempt_at.is_(None))
                        | (CommunicationMessage.next_attempt_at <= now),
                    )
                    .order_by(CommunicationMessage.created_at)
                    .limit(limit)
                    .with_for_update(skip_locked=True)
                    .execution_options(populate_existing=True)
                )
            )
            .scalars()
            .all()
        )

        attempted = 0
        for msg in rows:
            attempted += 1
            try:
                await NotificationGateway._dispatch_one(db, msg)
            except Exception as exc:  # noqa: BLE001 — isolate one poisoned row
                logger.error("dispatch failed for message %s: %s", msg.id, exc, exc_info=True)
                await db.rollback()
                # The rollback expired ``msg``: reload it async before
                # ``_mark_failed`` reads it, or the lazy load raises
                # MissingGreenlet and the row is never marked failed.
                await db.refresh(msg)
                await NotificationGateway._mark_failed(db, msg, str(exc))
        return attempted

    @staticmethod
    async def reap_stuck_sending(
        db: AsyncSession, older_than: timedelta = STALE_SENDING_AFTER
    ) -> int:
        """Return messages stuck in ``sending`` to ``failed`` so they are retried.

        ``_dispatch_one`` commits ``sending`` (and the spent attempt) before
        the adapter call, and only the adapter's answer moves the row on. If
        the process stops in between, nothing picks the row up again: the
        outbox only reads ``queued`` and ``failed``. The interrupted attempt
        stays counted, so a row that has used ``max_attempts`` ends ``failed``
        without a retry. A row stuck longer than ``RETRY_STUCK_SENDING_WITHIN``
        is failed for good. Returns the number of rows reaped.
        """
        cutoff = datetime.now(UTC) - older_than
        rows = (
            (
                await db.execute(
                    select(CommunicationMessage)
                    .where(
                        CommunicationMessage.status == "sending",
                        CommunicationMessage.updated_at < cutoff,
                    )
                    .with_for_update(skip_locked=True)
                    .execution_options(populate_existing=True)
                )
            )
            .scalars()
            .all()
        )
        now = datetime.now(UTC)
        too_old = now - RETRY_STUCK_SENDING_WITHIN
        for msg in rows:
            msg.status = "failed"
            if msg.updated_at < too_old:
                msg.error_message = "interrupted while sending; too old to retry"
                # The outbox reads ``failed`` rows with attempts left, also
                # with no ``next_attempt_at``: closing the budget ends it.
                msg.max_attempts = msg.attempts
                msg.next_attempt_at = None
                continue
            msg.error_message = "interrupted while sending (restart or crash)"
            # The row has already waited ``older_than``; no extra backoff.
            msg.next_attempt_at = now if msg.attempts < msg.max_attempts else None
        await db.commit()
        if rows:
            logger.warning("notifications reaped %d message(s) stuck in 'sending'", len(rows))
        for msg in rows:
            await NotificationGateway._publish(msg, EventType.NOTIFICATION_FAILED)
        return len(rows)

    @staticmethod
    async def _sms_within_limit(db: AsyncSession, clinic_id: UUID) -> bool:
        """Per-clinic SMS daily cap (UTC day, skips don't consume)."""
        settings = await NotificationService.get_clinic_settings(db, clinic_id)
        limit = (
            settings.sms_daily_limit if settings and settings.sms_daily_limit is not None else 100
        )
        if limit <= 0:
            return False
        day_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        used = (
            await db.execute(
                select(func.count())
                .select_from(CommunicationMessage)
                .where(
                    CommunicationMessage.clinic_id == clinic_id,
                    CommunicationMessage.channel == Channel.SMS.value,
                    CommunicationMessage.direction == "outbound",
                    CommunicationMessage.status != "skipped",
                    CommunicationMessage.created_at >= day_start,
                )
            )
        ).scalar_one()
        return used < limit

    @staticmethod
    async def _supporting_adapter(
        db: AsyncSession, clinic_id: UUID, channel: Channel | str
    ) -> ChannelAdapter | None:
        """Use the clinic's explicit adapter, or the registry's normal order."""
        adapter_name = await db.scalar(
            select(ClinicChannelSettings.adapter_name).where(
                ClinicChannelSettings.clinic_id == clinic_id,
                ClinicChannelSettings.channel == channel,
            )
        )
        if adapter_name:
            adapter = channel_registry.get_by_name(adapter_name)
            if adapter and adapter.channel == channel and await adapter.supports(db, clinic_id):
                return adapter
            return None

        for adapter in channel_registry.adapters_for_channel(channel):
            if await adapter.supports(db, clinic_id):
                return adapter
        return None

    @staticmethod
    async def check_dispatch_eligibility(
        db: AsyncSession,
        msg: CommunicationMessage,
        adapter: ChannelAdapter | None,
        *,
        check_visit: bool = True,
        care_without_consent: bool | None = None,
    ) -> str | None:
        """Re-evaluate visit freshness and patient consent before dispatch or retry.

        Returns a concrete skip code when the message must be skipped, or
        ``None`` when delivery is allowed.
        """
        if check_visit:
            visit_reason = await _visit_skip_reason(db, msg)
            if visit_reason:
                return visit_reason

        if msg.patient_id is None:
            if msg.channel in ("email", "whatsapp", "sms") and not (msg.to_address or "").strip():
                return "no_contact_address"
            return None

        patient = await NotificationGateway._load_patient(db, msg.clinic_id, msg.patient_id)
        prefs = await NotificationService.get_patient_preferences(db, msg.clinic_id, msg.patient_id)

        if patient is not None and patient.do_not_contact:
            return "do_not_contact"

        if NotificationService.opted_out_of_type(prefs, msg.template_key):
            return f"patient_opted_out_of_{msg.template_key}"

        if care_without_consent is None:
            care_without_consent = False
            if msg.message_kind != "session" and is_care_type(msg.template_key):
                clinic_settings = await NotificationService.get_clinic_settings(db, msg.clinic_id)
                care_without_consent = bool(
                    clinic_settings and clinic_settings.care_without_consent
                )
        verify_care_recipient = care_without_consent and msg.channel in ("email", "sms", "whatsapp")

        if verify_care_recipient or (prefs is not None and prefs.verified_consents is not None):
            allowed = (
                patient is not None
                and not patient.do_not_contact
                and NotificationService.verified_consent_allows(
                    prefs,
                    patient,
                    msg.channel,
                    msg.template_key,
                    care_without_consent=care_without_consent,
                )
                and not NotificationService.opted_out_of_type(prefs, msg.template_key)
                and getattr(prefs, f"{msg.channel}_enabled", True)
            )
            if allowed and msg.channel in ("email", "sms", "whatsapp"):
                address = patient.email if msg.channel == "email" else patient.phone
                normalize = getattr(adapter, "normalize_recipient", None) if adapter else None
                if msg.channel == "whatsapp" and normalize:
                    address = await normalize(db, msg.clinic_id, address)
                allowed = msg.to_address == address
            if not allowed:
                return "verified_consent_required"

        is_wa_session = msg.channel == Channel.WHATSAPP.value and msg.message_kind == "session"
        window_free = getattr(adapter, "session_window_free", False) if adapter else False

        if is_wa_session and adapter is not None:
            if not getattr(adapter, "supports_session_replies", True) or not (
                window_free or _session_window_open(prefs)
            ):
                return "whatsapp_session_closed"

        if (
            prefs is not None
            and msg.channel in ("email", "whatsapp", "sms", "push")
            and not getattr(prefs, f"{msg.channel}_enabled", True)
            and not (is_wa_session and not window_free)
        ):
            return f"patient_opted_out_{msg.channel}"

        requires_opt_in = getattr(adapter, "requires_whatsapp_opt_in", False) if adapter else False
        if requires_opt_in and not await NotificationGateway.has_whatsapp_consent(
            db,
            msg.clinic_id,
            patient,
            msg.template_key,
            care_without_consent=care_without_consent,
        ):
            return "whatsapp_consent_required"

        if msg.channel in ("email", "whatsapp", "sms") and not (msg.to_address or "").strip():
            return "no_contact_address"

        return None

    @staticmethod
    async def _dispatch_one(db: AsyncSession, msg: CommunicationMessage) -> None:
        # The batch lock taken in ``dispatch_outbox`` is released by the first
        # commit of an earlier row, so another tick can pick up and send this
        # one while we are still working through the batch. Re-read it under
        # its own lock and skip it if it is no longer due.
        msg = await db.scalar(
            select(CommunicationMessage)
            .where(CommunicationMessage.id == msg.id)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )
        if msg is None:
            return
        if (
            msg.status not in ("queued", "failed")
            or msg.attempts >= msg.max_attempts
            or (msg.next_attempt_at and msg.next_attempt_at > datetime.now(UTC))
        ):
            await db.commit()
            return
        skip_reason = await _visit_skip_reason(db, msg)
        if skip_reason:
            msg.status = "skipped"
            msg.error_message = skip_reason
            msg.next_attempt_at = None
            await db.commit()
            return
        adapter = await NotificationGateway._supporting_adapter(db, msg.clinic_id, msg.channel)
        if adapter is None:
            # Spend an attempt, or the message is retried for ever and goes
            # out, outdated, when the channel is reconnected.
            msg.attempts += 1
            await NotificationGateway._mark_failed(db, msg, f"no adapter for channel {msg.channel}")
            return

        care_without_consent = False
        if msg.message_kind != "session" and is_care_type(msg.template_key):
            clinic_settings = await NotificationService.get_clinic_settings(db, msg.clinic_id)
            care_without_consent = bool(clinic_settings and clinic_settings.care_without_consent)

        eligibility_skip = await NotificationGateway.check_dispatch_eligibility(
            db,
            msg,
            adapter,
            check_visit=False,
            care_without_consent=care_without_consent,
        )
        if eligibility_skip:
            msg.status = "skipped"
            msg.error_message = eligibility_skip
            msg.next_attempt_at = None
            await db.commit()
            return

        requires_opt_in = getattr(adapter, "requires_whatsapp_opt_in", False)

        # Template sends (re)render from the template at send time; session
        # (free-form) sends carry the literal text in msg.body_text.
        template = None
        if msg.message_kind == "template":
            template = await NotificationService.get_template(
                db,
                msg.clinic_id,
                msg.template_key,
                _locale_of(msg),
                channel=msg.channel,
                require_text=msg.channel == Channel.WHATSAPP
                and getattr(adapter, "manual_delivery", False),
            )
        msg.status = "sending"
        msg.attempts += 1
        # Recheck approval: adapter selection or template approval can change
        # while a proactive WhatsApp message is in the outbox.
        provider_template = (
            msg.channel == Channel.WHATSAPP
            and msg.message_kind == "template"
            and getattr(adapter, "requires_provider_template", True)
        )
        if provider_template and not _approved_provider_template(template):
            await NotificationGateway._mark_failed(db, msg, "no approved WhatsApp template")
            return

        # Release the row lock before delivery I/O.
        await db.commit()

        template_text = template.body_text if template else None
        literal_body = msg.body_text is not None and (
            not template_text or (msg.channel == Channel.WHATSAPP and not provider_template)
        )
        context = dict(msg.context_data or {})
        for metadata_key in METADATA_ONLY_KEYS:
            context.pop(metadata_key, None)
        context = await apply_budget_public_link_policy(
            db, msg.clinic_id, msg.template_key, context
        )
        if msg.channel != Channel.EMAIL:
            context = with_address_line(context)
        if provider_template:
            # Internal draft freshness metadata is not a provider variable.
            context.pop("appointment_start_at", None)
            context.pop("appointment_id", None)
        # Never pass internal references as template variables. Only the two
        # document events can request an attachment, never free-form context.
        from .documents import document_id

        context.pop("_pdf_id", None)
        metadata: dict = {"literal_body": literal_body}
        if pdf_id := document_id(msg):
            if msg.channel == Channel.EMAIL or getattr(adapter, "manual_delivery", False):
                metadata["pdf_id"] = pdf_id
        outbound = OutboundMessage(
            channel=Channel(msg.channel),
            to_address=msg.to_address,
            clinic_id=msg.clinic_id,
            template_key=msg.template_key,
            locale=_locale_of(msg),
            context=context,
            to_name=context.get("patient_name"),
            patient_id=msg.patient_id,
            message_kind=msg.message_kind,
            provider_template_name=template.provider_template_name if template else None,
            subject=template.subject if template else msg.subject,
            body_html=template.body_html if template else None,
            body_text=msg.body_text if literal_body else template_text,
            metadata=metadata,
        )

        result = await adapter.send(db, outbound)
        if result.status == SendStatus.SENT:
            msg.status = "sent"
            msg.sent_at = result.sent_at or datetime.now(UTC)
            msg.provider = result.provider
            msg.provider_message_id = result.provider_message_id
            msg.error_message = None
            await db.commit()
            await NotificationGateway.publish_sent(msg)
        elif result.status == SendStatus.DEFERRED:
            # The lock was released before calling the adapter. Erasure may
            # have cancelled and scrubbed the row while the adapter ran.
            # Patient preferences and contact updates take the patient lock
            # before cancelling drafts. Use the same order before publishing one.
            patient = None
            if msg.channel == Channel.WHATSAPP and msg.patient_id is not None:
                patient = await NotificationService.lock_whatsapp_patient(
                    db, msg.clinic_id, msg.patient_id
                )
            await db.refresh(msg, with_for_update=True)
            if msg.status != "sending":
                await db.commit()
                return
            if (patient is not None and patient.do_not_contact) or (
                requires_opt_in
                and not await NotificationGateway.has_whatsapp_consent(
                    db,
                    msg.clinic_id,
                    patient,
                    msg.template_key,
                    care_without_consent=care_without_consent,
                )
            ):
                msg.status = "skipped"
                msg.error_message = "whatsapp_consent_required"
                msg.next_attempt_at = None
                await db.commit()
                return
            msg.status = "awaiting_manual"
            if result.body_text is not None:
                msg.body_text = result.body_text
            msg.provider = result.provider
            msg.provider_message_id = result.provider_message_id
            msg.error_message = None
            msg.next_attempt_at = None
            await db.commit()
        elif result.status == SendStatus.SKIPPED:
            # The adapter resolved but had nothing to do (email globally
            # disabled, or a push with an empty body). That is an expected
            # outcome: record it without retrying or publishing a failure.
            msg.status = "skipped"
            msg.provider = result.provider
            msg.error_message = result.error_message[:2000] if result.error_message else None
            msg.next_attempt_at = None
            await db.commit()
        else:
            await NotificationGateway._mark_failed(db, msg, result.error_message or "send failed")

    @staticmethod
    async def _mark_failed(db: AsyncSession, msg: CommunicationMessage, error: str) -> None:
        msg.status = "failed"
        msg.error_message = error[:2000]
        if msg.attempts < msg.max_attempts:
            msg.next_attempt_at = datetime.now(UTC) + timedelta(
                seconds=_backoff_seconds(msg.attempts)
            )
        await db.commit()
        await NotificationGateway._publish(msg, EventType.NOTIFICATION_FAILED)

    # ------------------------------------------------------------------ delivery
    @staticmethod
    async def record_delivery_status(
        db: AsyncSession, clinic_id: UUID, provider_message_id: str, status: str
    ) -> CommunicationMessage | None:
        """Apply a vendor webhook delivery/read receipt. Clinic-scoped."""
        msg = (
            await db.execute(
                select(CommunicationMessage).where(
                    CommunicationMessage.clinic_id == clinic_id,
                    CommunicationMessage.provider_message_id == provider_message_id,
                )
            )
        ).scalar_one_or_none()
        if msg is None:
            return None
        now = datetime.now(UTC)
        if status == "delivered" and msg.status not in ("read",):
            msg.status = "delivered"
            msg.delivered_at = now
        elif status == "read":
            msg.status = "read"
            msg.read_at = now
            msg.delivered_at = msg.delivered_at or now
        elif status == "failed":
            msg.status = "failed"
        await db.commit()
        if msg.status in ("delivered", "read"):
            await NotificationGateway._publish(msg, EventType.NOTIFICATION_DELIVERED)
        return msg

    # ------------------------------------------------------------------ inbound
    @staticmethod
    async def record_inbound_reply(
        db: AsyncSession,
        clinic_id: UUID,
        *,
        channel: str,
        from_address: str,
        body: str,
        patient_id: UUID | None = None,
        provider_message_id: str | None = None,
        occurred_at: datetime | None = None,
    ) -> CommunicationMessage | None:
        """Record an inbound patient message as an `inbound` thread row.

        Idempotent on ``provider_message_id`` (the vendor's message id), opens
        the 24h session window (``last_inbound_at``), and publishes
        ``NOTIFICATION_REPLY_RECEIVED``. Returns ``None`` on a duplicate.
        """
        if provider_message_id:
            dup = (
                await db.execute(
                    select(CommunicationMessage.id).where(
                        CommunicationMessage.clinic_id == clinic_id,
                        CommunicationMessage.dedup_key == provider_message_id,
                    )
                )
            ).first()
            if dup:
                return None

        occurred = occurred_at or datetime.now(UTC)
        msg = CommunicationMessage(
            clinic_id=clinic_id,
            channel=channel,
            direction="inbound",
            to_address=from_address,
            patient_id=patient_id,
            template_key="inbound",
            message_kind="session",
            status="received",
            body_text=body,
            provider=channel,
            provider_message_id=provider_message_id,
            dedup_key=provider_message_id,
            sent_at=occurred,
        )
        db.add(msg)
        # Open the 24h free-form window so staff can reply.
        if patient_id:
            prefs = await NotificationService.get_or_create_patient_preferences(
                db, clinic_id, patient_id
            )
            prefs.last_inbound_at = occurred
        await db.commit()
        await db.refresh(msg)

        await event_bus.publish(
            EventType.NOTIFICATION_REPLY_RECEIVED,
            {
                "clinic_id": str(clinic_id),
                "patient_id": str(patient_id) if patient_id else None,
                "message_id": str(msg.id),
                "channel": channel,
                "from_address": from_address,
                "reply_text": body,
                "occurred_at": occurred.isoformat(),
            },
        )
        return msg

    @staticmethod
    async def resolve_patient_by_phone(db: AsyncSession, clinic_id: UUID, phone: str):
        """Resolve a clinic patient by phone, ignoring formatting.

        Exact match first, then a last-9-digits match so ``+34 600 11 22 33``
        finds a patient stored as ``600112233``. Clinic-scoped. Only a single
        match counts: a number shared by several patients (a family mobile)
        resolves to ``None`` rather than to whichever row comes back first,
        the same rule telephony's caller match follows (#965). Archived
        patients are ignored, so an archived duplicate does not hide the
        live patient and a reply is never attached to an archived file (#1525).
        """
        from app.modules.patients.models import Patient

        exact = (
            (
                await db.execute(
                    select(Patient)
                    .where(
                        Patient.clinic_id == clinic_id,
                        Patient.status != "archived",
                        Patient.phone == phone,
                    )
                    .limit(2)
                )
            )
            .scalars()
            .all()
        )
        if exact:
            return exact[0] if len(exact) == 1 else None

        digits = re.sub(r"\D", "", phone or "")
        if len(digits) < 6:
            return None
        suffix = digits[-9:]
        matches = (
            (
                await db.execute(
                    select(Patient)
                    .where(
                        Patient.clinic_id == clinic_id,
                        Patient.status != "archived",
                        Patient.phone.is_not(None),
                        func.regexp_replace(Patient.phone, r"\D", "", "g").like(f"%{suffix}"),
                    )
                    .limit(2)
                )
            )
            .scalars()
            .all()
        )
        return matches[0] if len(matches) == 1 else None

    # ------------------------------------------------------------------ helpers
    @staticmethod
    async def _load_patient(db: AsyncSession, clinic_id: UUID, patient_id: UUID | None):
        if not patient_id:
            return None
        from app.modules.patients.models import Patient

        return (
            await db.execute(
                select(Patient)
                .where(Patient.clinic_id == clinic_id, Patient.id == patient_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()

    @staticmethod
    async def has_whatsapp_consent(
        db: AsyncSession,
        clinic_id: UUID,
        patient,
        notification_type: str,
        *,
        care_without_consent: bool | None = None,
    ) -> bool:
        """Check the current affirmative WhatsApp consent and contact blocks."""
        if patient is None or patient.do_not_contact:
            return False
        if care_without_consent is None and is_care_type(notification_type):
            clinic_settings = await NotificationService.get_clinic_settings(db, clinic_id)
            care_without_consent = bool(clinic_settings and clinic_settings.care_without_consent)
        prefs = await NotificationService.get_patient_preferences(db, clinic_id, patient.id)
        if care_without_consent and is_care_type(notification_type):
            return bool(
                patient.status == "active"
                and patient.phone
                and (prefs is None or prefs.whatsapp_enabled)
                and NotificationService.verified_consent_allows(
                    prefs,
                    patient,
                    "whatsapp",
                    notification_type,
                    care_without_consent=True,
                )
                and not NotificationService.opted_out_of_type(prefs, notification_type)
            )
        return bool(
            prefs
            and prefs.whatsapp_enabled
            and prefs.whatsapp_opt_in_at
            and NotificationService.verified_consent_allows(
                prefs,
                patient,
                "whatsapp",
                notification_type,
                care_without_consent=False,
            )
            and not NotificationService.opted_out_of_type(prefs, notification_type)
        )

    @staticmethod
    async def _clinic_channels(db: AsyncSession, clinic_id: UUID) -> list[str]:
        """Clinic-wide auto-send channel order (never per-type).

        ``preferred_channel`` first; when ``fallback_enabled``, the other
        installed-and-connected channel follows. Never fan-out — the resolver
        picks the first viable entry.
        """
        settings = await NotificationService.get_clinic_settings(db, clinic_id)
        if settings is None:
            return ["email"]  # ponytail: missing row ⇒ email-only
        preferred = settings.preferred_channel or "email"
        order = [preferred]
        if settings.fallback_enabled:
            for channel in Channel:
                if channel.value == preferred:
                    continue
                if (
                    await NotificationGateway._supporting_adapter(db, clinic_id, channel)
                    is not None
                ):
                    order.append(channel.value)
        return order

    @staticmethod
    async def _resolve_channel(
        db,
        clinic_id,
        notification_type,
        patient,
        prefs,
        locale,
        requested,
        to_address,
        requested_kind=None,
        *,
        care_without_consent: bool = False,
    ):
        resolved, _ = await NotificationGateway._resolve_channel_with_reasons(
            db,
            clinic_id,
            notification_type,
            patient,
            prefs,
            locale,
            requested,
            to_address,
            requested_kind,
            care_without_consent=care_without_consent,
        )
        return resolved

    @staticmethod
    async def _resolve_channel_with_reasons(
        db,
        clinic_id,
        notification_type,
        patient,
        prefs,
        locale,
        requested,
        to_address,
        requested_kind=None,
        *,
        care_without_consent: bool = False,
    ):
        reasons: dict[str, str] = {}
        for name in requested:
            try:
                channel = Channel(name)
            except ValueError:
                reasons[name] = "channel_not_configured"
                continue
            if not NotificationService.verified_consent_allows(
                prefs,
                patient,
                channel,
                notification_type,
                care_without_consent=care_without_consent,
            ):
                reasons[name] = "verified_consent_required"
                continue
            adapter = await NotificationGateway._supporting_adapter(db, clinic_id, channel)
            if adapter is None:
                reasons[name] = "channel_not_configured"
                continue

            if channel == Channel.EMAIL:
                addr = (patient.email if patient else None) or to_address
                if not addr:
                    reasons[name] = "no_contact_address"
                    continue
                if prefs is not None and not prefs.email_enabled:
                    reasons[name] = "patient_opted_out_email"
                    continue
                return (channel, addr, "template"), reasons

            if channel == Channel.WHATSAPP:
                addr = patient.phone if patient else None
                if not addr:
                    reasons[name] = "no_contact_address"
                    continue
                care_wa_bypass = care_without_consent and is_care_type(notification_type)
                if (
                    getattr(adapter, "requires_whatsapp_opt_in", False)
                    and not care_wa_bypass
                    and not (prefs and prefs.whatsapp_enabled and prefs.whatsapp_opt_in_at)
                ):
                    reasons[name] = (
                        "patient_opted_out_whatsapp"
                        if (prefs is not None and not prefs.whatsapp_enabled)
                        else "whatsapp_consent_required"
                    )
                    continue
                # A session reply still requires an open patient-initiated window,
                # unless the adapter has no such window (``session_window_free``).
                if requested_kind == "session":
                    window_free = getattr(adapter, "session_window_free", False)
                    if not getattr(adapter, "supports_session_replies", True) or not (
                        window_free or _session_window_open(prefs)
                    ):
                        reasons[name] = "whatsapp_session_closed"
                        continue
                    # Without a patient-initiated window there is no implicit
                    # consent, so an explicit WhatsApp opt-out must still block.
                    if window_free and prefs is not None and not prefs.whatsapp_enabled:
                        reasons[name] = "patient_opted_out_whatsapp"
                        continue
                elif prefs is not None and not prefs.whatsapp_enabled:
                    reasons[name] = "patient_opted_out_whatsapp"
                    continue
                normalize = getattr(adapter, "normalize_recipient", None)
                if normalize:
                    addr = await normalize(db, clinic_id, addr)
                    if not addr:
                        reasons[name] = "invalid_contact_address"
                        continue
                if requested_kind == "session":
                    return (channel, addr, "session"), reasons
                if not getattr(adapter, "requires_provider_template", True):
                    return (channel, addr, "template"), reasons
                # Provider adapters require an approved Meta template (HSM).
                tmpl = await NotificationService.get_template(
                    db, clinic_id, notification_type, locale, channel="whatsapp"
                )
                provider_template = _approved_provider_template(tmpl)
                if not provider_template:
                    reasons[name] = "whatsapp_template_not_approved"
                    continue
                return (channel, addr, "template"), reasons

            if channel == Channel.SMS:
                # SMS rides patients.phone (E.164 single source of truth —
                # no separate sms_phone column in v1). Text-only: no
                # template approval, no session window, so both
                # message kinds resolve directly.
                addr = patient.phone if patient else None
                if not addr:
                    reasons[name] = "no_contact_address"
                    continue
                # Opt-out like email/whatsapp: an explicit
                # sms_enabled=False blocks (even force_send); a missing
                # prefs row does not block.
                if prefs is not None and not prefs.sms_enabled:
                    reasons[name] = "patient_opted_out_sms"
                    continue
                return (channel, addr, requested_kind or "template"), reasons
            if channel == Channel.PUSH:
                # Viable when the patient holds at least one browser
                # subscription; explicit push_enabled=False opts out (missing
                # prefs row does not block, like email/WhatsApp). The row's
                # to_address is a count label — delivery itself fans out
                # to subscriptions in the adapter.
                from .push import PushSubscriptionService

                if patient is None:
                    reasons[name] = "no_contact_address"
                    continue
                subs = await PushSubscriptionService.active_for_patient(db, clinic_id, patient.id)
                if not subs:
                    reasons[name] = "no_contact_address"
                    continue
                if prefs is not None and not prefs.push_enabled:
                    reasons[name] = "patient_opted_out_push"
                    continue
                addr = f"push:{len(subs)}"
                return (channel, addr, "template"), reasons
        return None, reasons

    @staticmethod
    async def _skip(
        db,
        clinic_id,
        notification_type,
        patient_id,
        to_address,
        reason,
        triggered_by_event,
        triggered_by_user_id,
        dedup_key: str | None = None,
        context_data: dict[str, Any] | None = None,
    ) -> CommunicationMessage:
        # A skip is logged once per message and reason (#1036), under its own
        # key: the message's key stays free for when the block is lifted.
        skip_key = f"skip:{reason}:{dedup_key}"[:200] if dedup_key else None
        if skip_key:
            logged = await db.scalar(
                select(CommunicationMessage).where(
                    CommunicationMessage.clinic_id == clinic_id,
                    CommunicationMessage.dedup_key == skip_key,
                )
            )
            if logged is not None:
                return logged
        logger.info("skip notification %s: %s", notification_type, reason)
        # Label the skip with the clinic's preferred channel — never a
        # hardcoded "email" when the attempt would have been WhatsApp.
        settings = await NotificationService.get_clinic_settings(db, clinic_id)
        channel = (settings.preferred_channel if settings else None) or "none"
        msg = CommunicationMessage(
            clinic_id=clinic_id,
            channel=channel,
            to_address=to_address or "",
            patient_id=patient_id,
            template_key=notification_type,
            status="skipped",
            error_message=reason,
            dedup_key=skip_key,
            context_data=context_data,
            triggered_by_event=triggered_by_event,
            triggered_by_user_id=triggered_by_user_id,
        )
        db.add(msg)
        await db.flush()
        return msg

    @staticmethod
    async def publish_sent(msg: CommunicationMessage) -> None:
        """Publish a recorded send after its transaction has committed."""
        await NotificationGateway._publish(msg, EventType.NOTIFICATION_SENT)

    @staticmethod
    async def _publish(msg: CommunicationMessage, event_type: str) -> None:
        occurred = msg.sent_at or msg.delivered_at or msg.created_at
        payload = {
            "clinic_id": str(msg.clinic_id),
            "patient_id": str(msg.patient_id) if msg.patient_id else None,
            "message_id": str(msg.id),
            "channel": msg.channel,
            "template_key": msg.template_key,
            "subject": msg.subject,
            "status": msg.status,
            "error_message": msg.error_message,
            "occurred_at": occurred.isoformat() if occurred else None,
        }
        await event_bus.publish(event_type, payload)

        # Dual-publish the legacy EMAIL_* events for one release so
        # patient_timeline keeps recording email comms unchanged.
        if msg.channel == Channel.EMAIL:
            legacy = {**payload, "email_log_id": str(msg.id), "recipient_email": msg.to_address}
            if event_type == EventType.NOTIFICATION_SENT:
                await event_bus.publish(EventType.EMAIL_SENT, legacy)
            elif event_type == EventType.NOTIFICATION_FAILED:
                await event_bus.publish(EventType.EMAIL_FAILED, legacy)


def _locale_of(msg: CommunicationMessage) -> str:
    ctx = msg.context_data or {}
    return ctx.get("locale") or "es"
