"""Message logs query, summary, retry/cancel actions, and patient consent status.

Keeps multi-tenant isolation (every query scoped to ``clinic_id``), reuses the
gateway's consent and dispatch rules on manual retry, and reads patient
communication status without mutating preferences on read.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User
from app.core.events import EventType
from app.core.text_search import fold_contains
from app.core.utils.dates import clinic_today_for, clinic_zone

from .channels import Channel
from .gateway import NotificationGateway
from .models import NOTIFICATION_TYPES, CommunicationMessage, NotificationPreference
from .schemas import (
    ChannelConsentStatus,
    EmailLogResponse,
    MessageLogsSummaryResponse,
    PatientConsentStatusResponse,
)
from .service import NotificationService

PENDING_STATUSES: tuple[str, ...] = ("queued", "sending", "awaiting_manual")
CANCELLED_BY_USER_CODE = "cancelled_by_user:"


def _retryable_failed_clause():
    """SQL predicate matching failed rows that the outbox will still retry."""
    return (CommunicationMessage.status == "failed") & (
        CommunicationMessage.attempts < CommunicationMessage.max_attempts
    )


def _pending_clause():
    """SQL predicate matching queued/sending/awaiting_manual and retrying failed rows."""
    return or_(
        CommunicationMessage.status.in_(PENDING_STATUSES),
        _retryable_failed_clause(),
    )


CONSENT_SKIP_EXACT: tuple[str, ...] = (
    "do_not_contact",
    "patient_opted_out",
    "verified_consent_required",
    "whatsapp_consent_required",
)
CONTACT_SKIP_REASONS: frozenset[str] = frozenset({"no_contact_address", "invalid_contact_address"})
CHANNEL_SKIP_REASONS: frozenset[str] = frozenset(
    {
        "channel_not_configured",
        "disabled_at_clinic_level",
        "manual_send_required",
        "whatsapp_template_not_approved",
        "whatsapp_session_closed",
        "sms_rate_limited",
        "adapter_uninstalled",
        "no_viable_channel",
    }
)
VISIT_SKIP_REASONS: frozenset[str] = frozenset({"appointment_inactive", "appointment_started"})


class MessageActionError(Exception):
    """Domain error raised when retrying or cancelling a message is rejected."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def effective_skip_reason(msg: CommunicationMessage) -> str | None:
    """Return the concrete skip code for a skipped message.

    When ``error_message`` holds the legacy coarse code ``no_viable_channel``
    and ``context_data`` carries ``skip_detail``, prefer the concrete detail.
    """
    if msg.status != "skipped":
        return None
    if msg.error_message == "no_viable_channel":
        detail = (msg.context_data or {}).get("skip_detail")
        if isinstance(detail, str) and detail:
            return detail
    return msg.error_message


def classify_skip_reason(reason: str | None) -> str | None:
    """Group a skip reason into a UI/filter category."""
    if not reason:
        return None
    if reason in CONSENT_SKIP_EXACT or reason.startswith("patient_opted_out_"):
        return "consent"
    if reason in CONTACT_SKIP_REASONS:
        return "contact"
    if reason in CHANNEL_SKIP_REASONS:
        return "channel"
    if reason in VISIT_SKIP_REASONS:
        return "visit"
    if reason.startswith("cancelado por ") or reason.startswith("cancelled_by"):
        return "cancelled"
    return "other"


def _consent_skip_clause():
    """SQL predicate matching rows skipped because of patient consent/opt-out."""
    skip_detail = CommunicationMessage.context_data["skip_detail"].astext
    return (CommunicationMessage.status == "skipped") & or_(
        CommunicationMessage.error_message.in_(CONSENT_SKIP_EXACT),
        CommunicationMessage.error_message.like("patient_opted_out_%"),
        skip_detail.in_(CONSENT_SKIP_EXACT),
        skip_detail.like("patient_opted_out_%"),
    )


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _serialize_log_row(
    msg: CommunicationMessage,
    patient_name: str | None = None,
) -> EmailLogResponse:
    reason = effective_skip_reason(msg)
    return EmailLogResponse(
        id=msg.id,
        clinic_id=msg.clinic_id,
        channel=msg.channel,
        direction=msg.direction,
        to_address=msg.to_address,
        patient_id=msg.patient_id,
        patient_name=patient_name,
        template_key=msg.template_key,
        subject=msg.subject,
        status=msg.status,
        status_reason=reason,
        skip_category=classify_skip_reason(reason),
        attempts=msg.attempts,
        max_attempts=msg.max_attempts,
        next_attempt_at=msg.next_attempt_at,
        provider=msg.provider,
        provider_message_id=msg.provider_message_id,
        error_message=msg.error_message if msg.status != "skipped" else None,
        sent_manually=msg.sent_manually,
        created_at=msg.created_at,
        sent_at=msg.sent_at,
        delivered_at=msg.delivered_at,
        read_at=msg.read_at,
        triggered_by_event=msg.triggered_by_event,
        triggered_by_user_id=msg.triggered_by_user_id,
    )


async def _date_bounds(
    db: AsyncSession,
    clinic_id: UUID,
    date_from: datetime | date | None,
    date_to: datetime | date | None,
) -> tuple[datetime | None, datetime | None, bool]:
    """Convert date/datetime filters to UTC bounds.

    Returns ``(start_utc, end_utc, end_is_exclusive)``. Date-only inputs use
    the clinic's local day boundaries converted to UTC so a Madrid clinic's
    day filter includes messages from its full calendar day.
    """
    tz = None
    needs_tz = (date_from is not None and not isinstance(date_from, datetime)) or (
        date_to is not None and not isinstance(date_to, datetime)
    )
    if needs_tz:
        clinic_tz = await db.scalar(select(Clinic.timezone).where(Clinic.id == clinic_id))
        tz = clinic_zone(clinic_tz)

    start_utc: datetime | None = None
    if date_from is not None:
        if isinstance(date_from, datetime):
            start_utc = (
                date_from.astimezone(UTC)
                if date_from.tzinfo is not None
                else date_from.replace(tzinfo=UTC)
            )
        else:
            start_utc = datetime(
                date_from.year, date_from.month, date_from.day, tzinfo=tz
            ).astimezone(UTC)

    end_utc: datetime | None = None
    end_exclusive = False
    if date_to is not None:
        if isinstance(date_to, datetime):
            end_utc = (
                date_to.astimezone(UTC)
                if date_to.tzinfo is not None
                else date_to.replace(tzinfo=UTC)
            )
        else:
            next_day = date_to + timedelta(days=1)
            end_utc = datetime(next_day.year, next_day.month, next_day.day, tzinfo=tz).astimezone(
                UTC
            )
            end_exclusive = True

    return start_utc, end_utc, end_exclusive


async def list_message_logs(
    db: AsyncSession,
    clinic_id: UUID,
    *,
    page: int = 1,
    page_size: int = 20,
    patient_id: UUID | None = None,
    status: str | None = None,
    template_key: str | None = None,
    channel: str | None = None,
    direction: Literal["outbound", "inbound", "all"] = "outbound",
    date_from: datetime | date | None = None,
    date_to: datetime | date | None = None,
    patient_search: str | None = None,
    skip_category: Literal["consent"] | None = None,
) -> tuple[list[EmailLogResponse], int]:
    """List communication messages for a clinic with stable ordering and patient names."""
    from app.modules.patients.models import Patient

    conditions = [CommunicationMessage.clinic_id == clinic_id]

    if direction != "all":
        conditions.append(CommunicationMessage.direction == direction)
    if patient_id is not None:
        conditions.append(CommunicationMessage.patient_id == patient_id)
    if channel:
        conditions.append(CommunicationMessage.channel == channel)
    if template_key:
        conditions.append(CommunicationMessage.template_key == template_key)

    if status:
        if status == "pending":
            conditions.append(_pending_clause())
        elif "," in status:
            parts = [part.strip() for part in status.split(",") if part.strip()]
            if parts:
                conditions.append(CommunicationMessage.status.in_(parts))
        else:
            conditions.append(CommunicationMessage.status == status)

    if skip_category == "consent":
        conditions.append(_consent_skip_clause())

    start_utc, end_utc, end_exclusive = await _date_bounds(db, clinic_id, date_from, date_to)
    if start_utc is not None:
        conditions.append(CommunicationMessage.created_at >= start_utc)
    if end_utc is not None:
        if end_exclusive:
            conditions.append(CommunicationMessage.created_at < end_utc)
        else:
            conditions.append(CommunicationMessage.created_at <= end_utc)

    patient_join_on = (Patient.id == CommunicationMessage.patient_id) & (
        Patient.clinic_id == clinic_id
    )

    search = (patient_search or "").strip()
    if search:
        pattern = f"%{_escape_like(search)}%"
        full_name_expr = func.concat(
            func.coalesce(Patient.first_name, ""),
            " ",
            func.coalesce(Patient.last_name, ""),
        )
        conditions.append(
            or_(
                fold_contains(full_name_expr, search),
                CommunicationMessage.to_address.ilike(pattern, escape="\\"),
            )
        )

    count_stmt = (
        select(func.count())
        .select_from(CommunicationMessage)
        .outerjoin(Patient, patient_join_on)
        .where(*conditions)
    )
    total = (await db.execute(count_stmt)).scalar() or 0

    rows_stmt = (
        select(CommunicationMessage, Patient.first_name, Patient.last_name)
        .outerjoin(Patient, patient_join_on)
        .where(*conditions)
        .order_by(CommunicationMessage.created_at.desc(), CommunicationMessage.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = (await db.execute(rows_stmt)).all()

    items: list[EmailLogResponse] = []
    for msg, first_name, last_name in rows:
        name = f"{first_name or ''} {last_name or ''}".strip() or None
        items.append(_serialize_log_row(msg, patient_name=name))
    return items, total


async def get_logs_summary(
    db: AsyncSession,
    clinic_id: UUID,
    *,
    days: int = 30,
    patient_id: UUID | None = None,
    direction: Literal["outbound", "inbound", "all"] = "outbound",
) -> MessageLogsSummaryResponse:
    """Return status counters for the logs header and navigation badge.

    The ``days`` window starts at the clinic's local midnight ``days`` days
    before today (``since``), the same bound ``list_message_logs`` applies
    to ``date_from=since``, so a counter click lists exactly what it counted.
    """
    now = datetime.now(UTC)
    since = await clinic_today_for(db, clinic_id) - timedelta(days=days)
    window_start, _, _ = await _date_bounds(db, clinic_id, since, None)
    week_start = now - timedelta(days=7)

    base = [CommunicationMessage.clinic_id == clinic_id]
    if direction != "all":
        base.append(CommunicationMessage.direction == direction)
    if patient_id is not None:
        base.append(CommunicationMessage.patient_id == patient_id)

    grouped = (
        await db.execute(
            select(CommunicationMessage.status, func.count())
            .where(*base, CommunicationMessage.created_at >= window_start)
            .group_by(CommunicationMessage.status)
        )
    ).all()
    by_status = {str(st): int(cnt) for st, cnt in grouped}

    pending = int(
        await db.scalar(
            select(func.count()).select_from(CommunicationMessage).where(*base, _pending_clause())
        )
        or 0
    )

    failed_last_7_days = int(
        await db.scalar(
            select(func.count())
            .select_from(CommunicationMessage)
            .where(
                *base,
                CommunicationMessage.status == "failed",
                CommunicationMessage.created_at >= week_start,
            )
        )
        or 0
    )

    skipped_consent = int(
        await db.scalar(
            select(func.count())
            .select_from(CommunicationMessage)
            .where(
                *base,
                CommunicationMessage.created_at >= window_start,
                _consent_skip_clause(),
            )
        )
        or 0
    )

    return MessageLogsSummaryResponse(
        days=days,
        since=since,
        failed=by_status.get("failed", 0),
        failed_last_7_days=failed_last_7_days,
        pending=pending,
        skipped_consent=skipped_consent,
        total=sum(by_status.values()),
        by_status=by_status,
    )


async def count_recent_failed_messages(
    db: AsyncSession,
    clinic_id: UUID,
    *,
    days: int = 7,
) -> int:
    """Lightweight count of failed outbound messages for the navigation badge."""
    since = datetime.now(UTC) - timedelta(days=days)
    return int(
        await db.scalar(
            select(func.count())
            .select_from(CommunicationMessage)
            .where(
                CommunicationMessage.clinic_id == clinic_id,
                CommunicationMessage.direction == "outbound",
                CommunicationMessage.status == "failed",
                CommunicationMessage.created_at >= since,
            )
        )
        or 0
    )


async def _patient_name_for(
    db: AsyncSession, clinic_id: UUID, patient_id: UUID | None
) -> str | None:
    if patient_id is None:
        return None
    from app.modules.patients.models import Patient

    row = (
        await db.execute(
            select(Patient.first_name, Patient.last_name).where(
                Patient.clinic_id == clinic_id,
                Patient.id == patient_id,
            )
        )
    ).first()
    if row is None:
        return None
    return f"{row[0] or ''} {row[1] or ''}".strip() or None


def _record_manual_action(
    msg: CommunicationMessage,
    *,
    action: str,
    user: User,
    now: datetime,
    extra: dict | None = None,
) -> None:
    ctx_data = dict(msg.context_data or {})
    actions = list(ctx_data.get("_manual_actions") or [])
    entry = {
        "action": action,
        "user_id": str(user.id),
        "user_name": user.full_name,
        "at": now.isoformat(),
    }
    if extra:
        entry.update(extra)
    actions.append(entry)
    ctx_data["_manual_actions"] = actions[-20:]
    msg.context_data = ctx_data


async def retry_failed_message(
    db: AsyncSession,
    clinic_id: UUID,
    message_id: UUID,
    actor: User,
) -> EmailLogResponse:
    """Re-queue a failed outbound message after re-checking consent and gateway rules.

    Mutates the row in place so ``dedup_key`` stays unique and idempotent.
    Resets ``attempts`` explicitly (auditable in ``context_data._manual_actions``)
    so messages that exhausted ``max_attempts`` can be retried by staff.
    """
    msg = await db.scalar(
        select(CommunicationMessage)
        .where(
            CommunicationMessage.id == message_id,
            CommunicationMessage.clinic_id == clinic_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if msg is None:
        raise MessageActionError(404, "Message not found")
    if msg.direction != "outbound" or msg.status != "failed":
        raise MessageActionError(409, "Only failed outbound messages can be retried")

    now = datetime.now(UTC)
    adapter = await NotificationGateway._supporting_adapter(db, msg.clinic_id, msg.channel)
    skip_reason = await NotificationGateway.check_dispatch_eligibility(db, msg, adapter)
    prev_attempts = msg.attempts

    if skip_reason is not None:
        msg.status = "skipped"
        msg.error_message = skip_reason
        msg.next_attempt_at = None
        msg.triggered_by_user_id = actor.id
        _record_manual_action(
            msg,
            action="retry_skipped",
            user=actor,
            now=now,
            extra={"previous_attempts": prev_attempts, "reason": skip_reason},
        )
        await db.commit()
        await db.refresh(msg)
        patient_name = await _patient_name_for(db, clinic_id, msg.patient_id)
        return _serialize_log_row(msg, patient_name=patient_name)

    msg.status = "queued"
    msg.attempts = 0
    if msg.max_attempts is None or msg.max_attempts < 5:
        msg.max_attempts = 5
    msg.next_attempt_at = now
    msg.error_message = None
    msg.provider_message_id = None
    msg.sent_at = None
    msg.delivered_at = None
    msg.read_at = None
    msg.triggered_by_user_id = actor.id
    _record_manual_action(
        msg,
        action="retry",
        user=actor,
        now=now,
        extra={"previous_attempts": prev_attempts},
    )
    await db.commit()
    await db.refresh(msg)
    await NotificationGateway._publish(msg, EventType.NOTIFICATION_QUEUED)
    patient_name = await _patient_name_for(db, clinic_id, msg.patient_id)
    return _serialize_log_row(msg, patient_name=patient_name)


async def cancel_pending_message(
    db: AsyncSession,
    clinic_id: UUID,
    message_id: UUID,
    actor: User,
) -> EmailLogResponse:
    """Cancel a queued, awaiting_manual, or retrying failed outbound message."""
    msg = await db.scalar(
        select(CommunicationMessage)
        .where(
            CommunicationMessage.id == message_id,
            CommunicationMessage.clinic_id == clinic_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if msg is None:
        raise MessageActionError(404, "Message not found")
    is_cancellable = msg.status in ("queued", "awaiting_manual") or (
        msg.status == "failed" and msg.attempts < msg.max_attempts
    )
    if msg.direction != "outbound" or not is_cancellable:
        raise MessageActionError(
            409,
            "Only queued, awaiting_manual, or retrying failed outbound messages can be cancelled",
        )

    now = datetime.now(UTC)
    msg.status = "skipped"
    msg.next_attempt_at = None
    msg.error_message = CANCELLED_BY_USER_CODE
    msg.triggered_by_user_id = actor.id
    _record_manual_action(
        msg,
        action="cancel",
        user=actor,
        now=now,
    )
    await db.commit()
    await db.refresh(msg)
    patient_name = await _patient_name_for(db, clinic_id, msg.patient_id)
    return _serialize_log_row(msg, patient_name=patient_name)


async def get_patient_consent_status(
    db: AsyncSession,
    clinic_id: UUID,
    patient_id: UUID,
) -> PatientConsentStatusResponse | None:
    """Read-only per-channel communication consent status for a clinic patient."""
    from app.modules.patients.models import Patient

    patient = await db.scalar(
        select(Patient).where(
            Patient.clinic_id == clinic_id,
            Patient.id == patient_id,
        )
    )
    if patient is None:
        return None

    prefs: NotificationPreference | None = await NotificationService.get_patient_preferences(
        db, clinic_id, patient_id
    )
    has_verified = prefs is not None and prefs.verified_consents is not None
    projection = prefs.verified_consents if has_verified and prefs else {}

    whatsapp_adapter = await NotificationGateway._supporting_adapter(
        db, clinic_id, Channel.WHATSAPP
    )
    whatsapp_opt_in_required = getattr(whatsapp_adapter, "requires_whatsapp_opt_in", False)

    channel_items: list[ChannelConsentStatus] = []
    for ch in (Channel.EMAIL, Channel.WHATSAPP, Channel.SMS):
        ch_name = ch.value
        address = patient.email if ch == Channel.EMAIL else patient.phone
        has_contact = bool(address and address.strip())
        enabled = getattr(prefs, f"{ch_name}_enabled", True) if prefs is not None else True
        opt_in_at = (
            prefs.whatsapp_opt_in_at
            if (prefs is not None and ch == Channel.WHATSAPP)
            else (prefs.sms_opt_in_at if (prefs is not None and ch == Channel.SMS) else None)
        )
        adapter = (
            whatsapp_adapter
            if ch == Channel.WHATSAPP
            else await NotificationGateway._supporting_adapter(db, clinic_id, ch)
        )
        channel_configured = adapter is not None

        verified_ok: bool | None = None
        if has_verified:
            verified_ok = bool(
                has_contact
                and patient.status == "active"
                and projection.get(ch_name) == NotificationService.contact_binding(patient, address)
            )

        if not has_contact:
            ch_status: Literal[
                "allowed", "blocked_by_patient", "unverified_consent", "missing_contact"
            ] = "missing_contact"
        elif patient.do_not_contact or not enabled:
            ch_status = "blocked_by_patient"
        elif has_verified and not verified_ok:
            ch_status = "unverified_consent"
        elif ch == Channel.WHATSAPP and whatsapp_opt_in_required and not opt_in_at:
            ch_status = "unverified_consent"
        else:
            ch_status = "allowed"

        channel_items.append(
            ChannelConsentStatus(
                channel=ch_name,
                status=ch_status,
                enabled=enabled,
                has_contact=has_contact,
                opt_in_at=opt_in_at,
                verified=verified_ok,
                channel_configured=channel_configured,
            )
        )

    stored_prefs = (prefs.preferences or {}) if prefs is not None else {}
    effective_prefs: dict[str, bool] = {}
    blocked_types: list[str] = []
    for ntype in NOTIFICATION_TYPES:
        allowed_type = stored_prefs.get(ntype, True) is not False
        if has_verified and ntype == "appointment_reminder" and not projection.get(ntype):
            allowed_type = False
        effective_prefs[ntype] = allowed_type
        if not allowed_type:
            blocked_types.append(ntype)

    return PatientConsentStatusResponse(
        patient_id=patient.id,
        do_not_contact=bool(patient.do_not_contact),
        has_verified_consents=has_verified,
        channels=channel_items,
        blocked_types=blocked_types,
        preferences=effective_prefs,
        preferred_locale=prefs.preferred_locale if prefs is not None else None,
    )
