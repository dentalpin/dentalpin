"""Availability and transactional lifecycle for clinic booking.

Availability is that of the one professional configured in the settings:
the ``schedules`` module supplies their hours, and only their active
appointments and live holds block a slot. Other professionals' appointments
never do. On acceptance reception may pick another professional or a
cabinet; the overlap check then runs for the chosen resources.

Every write takes the shared ``agenda:clinic:`` lock and rechecks under it.
The agenda only takes that lock; the hard overlap check lives here (#905).
"""

import hashlib
import logging
import re
import secrets
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, func, literal, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.config import settings
from app.core.auth.models import Clinic, User
from app.core.auth.rbac import has_permission_for
from app.core.email.encryption import decrypt_password, encrypt_password
from app.core.settings.service import ClinicSettingsService
from app.modules.agenda.ics import build_patient_calendar
from app.modules.agenda.locks import lock_clinic
from app.modules.agenda.models import Appointment
from app.modules.agenda.service import (
    AppointmentService,
    CabinetService,
    InvalidTransitionError,
    PatientNotFoundError,
)
from app.modules.notifications.gateway import NotificationGateway
from app.modules.notifications.models import ClinicNotificationSettings
from app.modules.notifications.service import (
    NotificationService,
    appointment_when_context,
    resolve_clinic_communication_locale,
)
from app.modules.patients.models import Patient
from app.modules.patients.service import PatientService
from app.modules.schedules.services.availability import AvailabilityService
from app.modules.schedules.services.clinic_hours import ClinicHoursService

from . import manage
from .exceptions import (
    BookingConflictError,
    BookingForbiddenError,
    BookingGoneError,
    BookingNotFoundError,
    BookingRateLimitedError,
    BookingUnavailableError,
    BookingValidationError,
)
from .logo import sanitize_logo
from .models import BookingRequest, BookingSettings
from .schemas import (
    AcceptInput,
    IntegrationRequestInput,
    LogoInput,
    RejectInput,
    RequestInput,
    SettingsInput,
    SettingsOut,
    https_origin,
)

logger = logging.getLogger(__name__)

ACTIVE = ("scheduled", "confirmed", "checked_in", "in_treatment")
CONFIRMED_GRACE = timedelta(days=7)
PAGE_SIZE = 50
SLOT_TAKEN = "Time slot is no longer available"
SLOT_OCCUPIED = "Time slot is occupied; choose another time"
LIMIT_REACHED = "Booking limit reached"
PATIENT_LIMIT_REACHED = "Active request limit reached"
# obk_ prefix for secret scanning, mirroring tel_ / dp_ / whsec_.
INTEGRATION_SECRET_PREFIX = "obk_"


def find_reason(config: BookingSettings, reason_id: str | None, *, active: bool = True):
    return next(
        (r for r in (config.reasons or []) if r["id"] == reason_id and (r["active"] or not active)),
        None,
    )


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def confirmed_deadline():
    """SQL expression for when an undecided confirmed request lapses (#1630)."""
    return BookingRequest.start_time + CONFIRMED_GRACE


def confirmed_is_live(now: datetime):
    """Confirmed requests still open for reception (until ``start_time + CONFIRMED_GRACE``)."""
    return and_(BookingRequest.status == "confirmed", confirmed_deadline() > now)


def confirmed_is_expired(now: datetime):
    """Confirmed requests past their decision grace window."""
    return and_(BookingRequest.status == "confirmed", confirmed_deadline() <= now)


def live_hold(now: datetime):
    return or_(
        and_(
            BookingRequest.status == "pending_confirmation",
            BookingRequest.confirmation_deadline > now,
        ),
        and_(BookingRequest.status == "confirmed", BookingRequest.start_time > now),
    )


def inbox_pending(now: datetime):
    """Requests shown in the pending inbox: live confirmations or confirmed
    requests still within ``CONFIRMED_GRACE`` (#1630). Kept separate from
    ``live_hold`` so a past-slot confirmed request stops blocking slots,
    quotas and ``active_patient_limit`` once its requested start passes."""
    return or_(
        and_(
            BookingRequest.status == "pending_confirmation",
            BookingRequest.confirmation_deadline > now,
        ),
        confirmed_is_live(now),
    )


def handled_filter(status: str, now: datetime):
    """Rows of the handled history. ``expired`` also covers rows past their
    deadline that the periodic cleanup has not marked yet (same two rules)."""
    if status == "expired":
        return or_(
            BookingRequest.status == "expired",
            and_(
                BookingRequest.status == "pending_confirmation",
                BookingRequest.confirmation_deadline <= now,
            ),
            confirmed_is_expired(now),
        )
    return BookingRequest.status == status


def decision_time():
    """When the request was decided; for lapsed rows the cleanup would set the
    same instant (the confirmation deadline, or ``start_time + CONFIRMED_GRACE``)."""
    return func.coalesce(
        BookingRequest.decided_at,
        case(
            (BookingRequest.status == "pending_confirmation", BookingRequest.confirmation_deadline),
            else_=confirmed_deadline(),
        ),
    )


def effective_status(row: BookingRequest, now: datetime) -> str:
    """Stored status, or ``expired`` for a confirmed request past its grace
    window that the periodic cleanup has not marked yet."""
    if row.status == "confirmed" and row.start_time + CONFIRMED_GRACE <= now:
        return "expired"
    return row.status


def minutes(value):
    """A SQL interval of ``value`` minutes (a column, expression or number)."""
    return func.make_interval(0, 0, 0, 0, 0, value)


async def occupied(
    db: AsyncSession,
    clinic_id: UUID,
    start: datetime,
    end: datetime,
    now: datetime,
    *,
    professional_id: UUID,
    cabinet_id: UUID | None = None,
    exclude: UUID | None = None,
) -> bool:
    """Whether the professional (or the chosen cabinet) is busy in the interval.

    Active appointments block when they use the same professional or the same
    cabinet; live holds belong to one professional and block only theirs.
    An appointment created from a request keeps that request's buffers, and a
    hold carries its own: both widen what they block.
    """
    resources = [Appointment.professional_id == professional_id]
    if cabinet_id is not None:
        resources.append(Appointment.cabinet_id == cabinet_id)
    appointment = await db.scalar(
        select(Appointment.id)
        .outerjoin(
            BookingRequest,
            and_(
                BookingRequest.appointment_id == Appointment.id, BookingRequest.status == "accepted"
            ),
        )
        .where(
            Appointment.clinic_id == clinic_id,
            Appointment.status.in_(ACTIVE),
            Appointment.start_time - minutes(func.coalesce(BookingRequest.buffer_before, 0)) < end,
            Appointment.end_time + minutes(func.coalesce(BookingRequest.buffer_after, 0)) > start,
            or_(*resources),
        )
        .limit(1)
    )
    if appointment is not None:
        return True
    query = select(BookingRequest.id).where(
        BookingRequest.clinic_id == clinic_id,
        BookingRequest.professional_id == professional_id,
        live_hold(now),
        BookingRequest.start_time - minutes(BookingRequest.buffer_before) < end,
        BookingRequest.end_time + minutes(BookingRequest.buffer_after) > start,
    )
    if exclude is not None:
        query = query.where(BookingRequest.id != exclude)
    return await db.scalar(query.limit(1)) is not None


async def bookable_professional(db: AsyncSession, clinic_id: UUID, professional_id: UUID) -> bool:
    """Whether the user is active and still a professional member of the clinic.

    Settings validate the professional only when saved; a later deactivation or
    removal from the clinic must stop the public page from booking them (#1100).
    """
    return await AppointmentService.validate_professional_access(
        db, clinic_id, professional_id
    ) and bool(
        await db.scalar(select(User.id).where(User.id == professional_id, User.is_active.is_(True)))
    )


def _local_day(day: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    begin = datetime.combine(day, time.min, tzinfo=zone).astimezone(UTC)
    finish = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone).astimezone(UTC)
    return begin, finish


async def limit_reached(
    db: AsyncSession,
    clinic_id: UUID,
    config: BookingSettings,
    reason: dict | None,
    day: date,
    zone: ZoneInfo,
    now: datetime,
) -> bool:
    """Whether a clinic-wide or per-reason daily/weekly quota is used up.

    Quotas belong to the configured professional: a request counts while it is
    a live hold of theirs, or once accepted when the appointment is theirs
    (reception may have given it to someone else, which frees their quota).
    An accepted request counts on its appointment's day, so a visit reception
    moved counts on the new day; a cancelled or no-show one stops counting (#1310).
    """
    day_start, day_end = _local_day(day, zone)
    monday = day - timedelta(days=day.weekday())
    week_start, _ = _local_day(monday, zone)
    _, week_end = _local_day(monday + timedelta(days=6), zone)
    reason = reason or {}
    for begin, finish, limit, reason_id in (
        (day_start, day_end, config.daily_limit, None),
        (week_start, week_end, config.weekly_limit, None),
        (day_start, day_end, reason.get("daily_limit"), reason.get("id")),
        (week_start, week_end, reason.get("weekly_limit"), reason.get("id")),
    ):
        if limit is None:
            continue
        query = (
            select(func.count())
            .select_from(BookingRequest)
            .outerjoin(Appointment, Appointment.id == BookingRequest.appointment_id)
            .where(
                BookingRequest.clinic_id == clinic_id,
                func.coalesce(Appointment.start_time, BookingRequest.start_time) >= begin,
                func.coalesce(Appointment.start_time, BookingRequest.start_time) < finish,
                or_(
                    and_(live_hold(now), BookingRequest.professional_id == config.professional_id),
                    and_(
                        BookingRequest.status == "accepted",
                        func.coalesce(Appointment.professional_id, BookingRequest.professional_id)
                        == config.professional_id,
                        func.coalesce(Appointment.status, "scheduled").notin_(
                            ("cancelled", "no_show")
                        ),
                    ),
                ),
            )
        )
        if reason_id:
            query = query.where(BookingRequest.reason == reason_id)
        if await db.scalar(query) >= limit:
            return True
    return False


async def slots(
    db: AsyncSession,
    clinic_id: UUID,
    config: BookingSettings,
    day: date,
    now: datetime,
    duration_minutes: int | None = None,
    reason: dict | None = None,
) -> list[datetime]:
    professional_id = config.professional_id
    if professional_id is None:
        return []
    # Check the booking window before resolving hours, so a day far outside
    # it (e.g. 9999-12-31) answers [] instead of reaching the resolver (#1101).
    zone = ZoneInfo(await ClinicHoursService.get_clinic_timezone(db, clinic_id))
    today = now.astimezone(zone).date()
    if day < today or day > today + timedelta(days=config.window_days):
        return []
    _, ranges = await AvailabilityService.resolve(
        db, clinic_id, day, day, professional_id=professional_id
    )
    if await limit_reached(db, clinic_id, config, reason, day, zone, now):
        return []
    limits = await ClinicSettingsService.get_values(db, clinic_id, "online_booking")
    weekday = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")[
        day.weekday()
    ]
    latest_start = limits[f"latest_start_{weekday}_minutes"]
    duration = timedelta(minutes=duration_minutes or config.slot_minutes)
    step = timedelta(minutes=config.slot_minutes)
    before = timedelta(minutes=(reason or {}).get("buffer_before", 0))
    after = timedelta(minutes=(reason or {}).get("buffer_after", 0))
    windows = [window for window in ranges if window.state == "open"]
    if not windows:
        return []
    start = min(window.start for window in windows)
    end = max(window.end for window in windows)
    # Buffers are minutes (at most 8 h each), so widen the fetch by that much.
    reach = timedelta(hours=8)
    appointments = (
        await db.execute(
            select(
                Appointment.start_time,
                Appointment.end_time,
                func.coalesce(BookingRequest.buffer_before, 0),
                func.coalesce(BookingRequest.buffer_after, 0),
            )
            .outerjoin(
                BookingRequest,
                and_(
                    BookingRequest.appointment_id == Appointment.id,
                    BookingRequest.status == "accepted",
                ),
            )
            .where(
                Appointment.clinic_id == clinic_id,
                Appointment.professional_id == professional_id,
                Appointment.status.in_(ACTIVE),
                Appointment.start_time < end + after + reach,
                Appointment.end_time > start - before - reach,
            )
        )
    ).all()
    holds = (
        await db.execute(
            select(
                BookingRequest.start_time,
                BookingRequest.end_time,
                BookingRequest.buffer_before,
                BookingRequest.buffer_after,
            ).where(
                BookingRequest.clinic_id == clinic_id,
                BookingRequest.professional_id == professional_id,
                live_hold(now),
                BookingRequest.start_time < end + after + reach,
                BookingRequest.end_time > start - before - reach,
            )
        )
    ).all()
    busy = [
        (begin - timedelta(minutes=pre), finish + timedelta(minutes=post))
        for begin, finish, pre, post in (*appointments, *holds)
    ]
    result = []
    for window in windows:
        cursor = window.start.astimezone(UTC)
        stop = window.end.astimezone(UTC)
        while cursor + duration <= stop:
            local_start = cursor.astimezone(zone)
            if (
                (latest_start is None or local_start.hour * 60 + local_start.minute <= latest_start)
                and cursor >= now + timedelta(minutes=config.min_notice_minutes)
                and not any(
                    begin < cursor + duration + after and finish > cursor - before
                    for begin, finish in busy
                )
            ):
                result.append(cursor)
            cursor += step
    return result


async def reserve(
    db: AsyncSession, clinic_id: UUID, config: BookingSettings, item: BookingRequest, now: datetime
) -> None:
    await lock_clinic(db, clinic_id)
    now = datetime.now(UTC)
    # Reload settings after waiting; an administrator may have disabled booking
    # or changed the professional.
    await db.refresh(config)
    if (
        not config.enabled
        or config.professional_id is None
        or not await bookable_professional(db, clinic_id, config.professional_id)
    ):
        raise BookingConflictError("Booking is disabled")
    item.professional_id = config.professional_id
    reason = find_reason(config, item.reason)
    if reason is None:
        raise BookingConflictError("Visit reason is no longer available")
    duration_minutes = reason["duration_minutes"]
    item.end_time = item.start_time + timedelta(minutes=duration_minutes)
    item.buffer_before = reason.get("buffer_before", 0)
    item.buffer_after = reason.get("buffer_after", 0)
    zone_name, _ = await AvailabilityService.resolve(
        db,
        clinic_id,
        item.start_time.date(),
        item.start_time.date(),
        professional_id=config.professional_id,
    )
    zone = ZoneInfo(zone_name)
    day = item.start_time.astimezone(zone).date()
    if await limit_reached(db, clinic_id, config, reason, day, zone, now):
        raise BookingConflictError(LIMIT_REACHED)
    if config.active_patient_limit:
        # Pending holds the same contact already has with this professional.
        # A request from an integration may carry no email: match the phone only.
        contact = [BookingRequest.contact_phone == item.contact_phone]
        if item.contact_email:
            contact.append(func.lower(BookingRequest.contact_email) == item.contact_email.lower())
        active = await db.scalar(
            select(func.count())
            .select_from(BookingRequest)
            .where(
                BookingRequest.clinic_id == clinic_id,
                BookingRequest.professional_id == config.professional_id,
                live_hold(now),
                or_(*contact),
            )
        )
        if active >= config.active_patient_limit:
            raise BookingConflictError(PATIENT_LIMIT_REACHED)
    allowed = await slots(db, clinic_id, config, day, now, duration_minutes, reason)
    if item.start_time.astimezone(UTC) not in allowed:
        raise BookingConflictError(SLOT_TAKEN)
    db.add(item)
    await db.flush()


async def _locked_request(db: AsyncSession, clinic_id: UUID, *clauses) -> BookingRequest | None:
    return await db.scalar(
        select(BookingRequest)
        .where(BookingRequest.clinic_id == clinic_id, *clauses)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _confirmation_hours(minutes: int) -> int | None:
    """Share the exact whole-hour window between the public page and system email."""
    hours, remainder = divmod(minutes, 60)
    return hours if not remainder else None


async def _queue_email(
    db: AsyncSession,
    clinic_id: UUID,
    item: BookingRequest,
    notification_type: str,
    *,
    locale: str | None = None,
    **extra: object,
) -> str | None:
    """Queue the email and return the clinic phone used for the public receipt.

    The requester is not a patient, so only the recipient address is passed.
    Both messages answer the requester's own action: ``force_send`` skips the
    clinic's per-type enable/auto-send switches, and the channel is pinned to
    email whatever channel the clinic prefers for patient reminders.
    """
    clinic = await db.get(Clinic, clinic_id)
    phone = clinic.phone if clinic else None
    if notification_type == "booking_received":
        phone = (phone or "").strip() or None
    context = {
        "patient_name": item.contact_name,
        "clinic_name": clinic.name if clinic else "DentalPin",
        "clinic_phone": phone,
        "clinic_address": clinic.address if clinic else None,
        # Dated in the language the message renders in (#1211).
        **appointment_when_context(
            item.start_time,
            clinic,
            locale or await resolve_clinic_communication_locale(db, clinic_id),
        ),
        **extra,
    }
    queued = await NotificationGateway.enqueue(
        db,
        clinic_id,
        notification_type,
        context=context,
        to_address=item.contact_email,
        channels=["email"],
        force_send=True,
        dedup_key=f"online_booking:{notification_type}:{item.id}",
    )
    if queued is None:
        return phone
    if queued.status == "skipped":
        if notification_type == "booking_received":
            logger.warning("Booking receipt skipped for clinic %s", clinic_id)
            return phone
        raise BookingUnavailableError("Email delivery unavailable")
    if locale:
        # The requester picked a language in the public widget; the gateway
        # would otherwise use the clinic's. Dispatch renders in this locale.
        queued.context_data = {**queued.context_data, "locale": locale}
    return phone


async def _queue_staff_alerts(
    db: AsyncSession, clinic_id: UUID, config: BookingSettings, item: BookingRequest
) -> None:
    """Only the outbox worker sends mail, once the confirmation commits."""
    recipients = config.staff_emails
    if not recipients:
        return
    origins = settings.allowed_origins_list
    origin = https_origin(origins[0].rstrip("/"), allow_local=True) if origins else None
    if not origin:
        logger.error("Booking staff alert skipped: invalid first ALLOWED_ORIGINS entry")
        return

    # Savepoints keep a failed lookup or enqueue from aborting the confirmation.
    try:
        async with db.begin_nested():
            clinic = await db.get(Clinic, clinic_id)
            professional = await db.get(User, item.professional_id)
            locale = await resolve_clinic_communication_locale(db, clinic_id)
            reason = find_reason(config, item.reason, active=False)
            language = "es" if locale.startswith("es") else "en"
            context = {
                **appointment_when_context(item.start_time, clinic, locale),
                "professional_name": professional.full_name if professional else "—",
                "reason": reason[f"name_{language}"] if reason else "—",
                "inbox_url": f"{origin}/online-booking",
            }
    except Exception:
        logger.error("Could not prepare booking staff alerts for clinic %s", clinic_id)
        return

    for index, address in enumerate(recipients):
        try:
            async with db.begin_nested():
                queued = await NotificationGateway.enqueue(
                    db,
                    clinic_id,
                    "booking_staff_alert",
                    context=context,
                    to_address=address,
                    channels=["email"],
                    force_send=True,
                    dedup_key=f"online_booking:staff:{item.id}:{index}",
                )
                if queued is not None and queued.status == "skipped":
                    logger.warning("Booking staff alert skipped for clinic %s", clinic_id)
        except Exception:
            logger.error("Could not queue booking staff alert for clinic %s", clinic_id)


Replaced = aliased(Appointment)


class BookingService:
    """Clinic-scoped booking operations; HTTP transport is handled by the router."""

    @staticmethod
    async def public_settings(db: AsyncSession, clinic_id: UUID) -> BookingSettings:
        config = await db.get(BookingSettings, clinic_id)
        if (
            config is None
            or not config.enabled
            or not config.public_url
            or not config.professional_id
            or not await bookable_professional(db, clinic_id, config.professional_id)
        ):
            raise BookingNotFoundError("Booking unavailable")
        return config

    @staticmethod
    async def get_settings(db: AsyncSession, clinic_id: UUID) -> SettingsOut:
        config = await db.get(BookingSettings, clinic_id)
        base = (
            SettingsInput()
            if config is None
            else SettingsInput.model_validate(config, from_attributes=True)
        )
        return SettingsOut(
            **base.model_dump(),
            manage_links_signing_configured=manage.can_sign(),
        )

    @staticmethod
    async def update_settings(db: AsyncSession, clinic_id: UUID, data: SettingsInput):
        if data.enabled and (not data.public_url or not data.professional_id):
            raise BookingValidationError("A public URL and professional are required")
        member = False
        if data.professional_id:
            member = await AppointmentService.validate_professional_access(
                db, clinic_id, data.professional_id
            )
        if data.enabled:
            # Enabling for an inactive user would leave the public page unavailable.
            if not member or not await bookable_professional(db, clinic_id, data.professional_id):
                raise BookingValidationError("Invalid professional")
        elif data.professional_id and not member:
            # Switching off must stay possible once the professional left the
            # clinic (#1149), but an id that is not a professional of this
            # clinic is never stored.
            data = data.model_copy(update={"professional_id": None})
        await lock_clinic(db, clinic_id)
        config = await db.get(BookingSettings, clinic_id)
        if config is None:
            config = BookingSettings(clinic_id=clinic_id)
            db.add(config)
        elif config.reasons and not {r["id"] for r in config.reasons} <= {
            r.id for r in data.reasons
        }:
            raise BookingValidationError(
                "Existing reasons must be retained; deactivate them instead"
            )
        for key, value in data.model_dump().items():
            setattr(config, key, value)
        for reason in data.reasons:
            if reason.id in {"first_visit", "checkup"}:
                setattr(config, f"{reason.id}_minutes", reason.duration_minutes)
        await db.flush()
        return SettingsOut(
            **data.model_dump(),
            manage_links_signing_configured=manage.can_sign(),
        )

    @staticmethod
    async def upload_logo(db: AsyncSession, clinic_id: UUID, data: LogoInput) -> None:
        try:
            sanitized = sanitize_logo(data.data, data.filename)
        except ValueError as exc:
            raise BookingValidationError("Invalid logo image") from exc
        await lock_clinic(db, clinic_id)
        config = await db.get(BookingSettings, clinic_id)
        if config is None:
            raise BookingConflictError("Save booking settings first")
        config.logo_data = sanitized
        await db.flush()

    @staticmethod
    async def settings_logo(db: AsyncSession, clinic_id: UUID) -> bytes:
        config = await db.get(BookingSettings, clinic_id)
        if not config or not config.logo_data:
            raise BookingNotFoundError("Logo unavailable")
        return config.logo_data

    @staticmethod
    async def delete_logo(db: AsyncSession, clinic_id: UUID) -> None:
        await lock_clinic(db, clinic_id)
        config = await db.get(BookingSettings, clinic_id)
        if config:
            config.logo_data = None
            await db.flush()

    @staticmethod
    async def public_logo(db: AsyncSession, clinic_id: UUID) -> bytes:
        config = await BookingService.public_settings(db, clinic_id)
        if not config.logo_data:
            raise BookingNotFoundError("Logo unavailable")
        return config.logo_data

    @staticmethod
    async def public_config(db: AsyncSession, clinic_id: UUID) -> dict:
        config = await BookingService.public_settings(db, clinic_id)
        logo = f"/api/v1/online_booking/public/{clinic_id}/logo" if config.logo_data else None
        clinic = await db.get(Clinic, clinic_id)
        module_settings = await ClinicSettingsService.get_values(db, clinic_id, "online_booking")
        return {
            "clinic_name": clinic.name if clinic else "",
            "slot_minutes": config.slot_minutes,
            "window_days": config.window_days,
            "ask_existing_patient": config.ask_existing_patient,
            "allow_comment": config.allow_comment,
            "redirect_url": config.redirect_url,
            "privacy_url": config.privacy_url,
            "embed_origins": config.embed_origins or [],
            "branding": {
                "logo_url": logo,
                "logo_includes_name": bool(logo and module_settings["logo_includes_name"]),
                "accent_color": config.accent_color,
                "title_es": config.title_es,
                "intro_es": config.intro_es,
                "title_en": config.title_en,
                "intro_en": config.intro_en,
            },
            "timezone": await ClinicHoursService.get_clinic_timezone(db, clinic_id),
            "reasons": [reason for reason in config.reasons if reason["active"]],
        }

    @staticmethod
    async def availability(
        db: AsyncSession,
        clinic_id: UUID,
        day: date | None,
        from_day: date | None,
        days: int,
        reason: str | None = None,
    ) -> dict:
        config = await BookingService.public_settings(db, clinic_id)
        if (day is None) == (from_day is None):
            raise BookingValidationError("Provide day or from_day")
        now = datetime.now(UTC)
        selected = find_reason(config, reason) if reason else None
        if reason and selected is None:
            raise BookingValidationError("Invalid visit reason")
        duration_minutes = selected["duration_minutes"] if selected else None
        if day is not None:
            starts = await slots(db, clinic_id, config, day, now, duration_minutes, selected)
            return {
                "starts": [start.isoformat() for start in starts],
                "slot_minutes": config.slot_minutes,
            }
        if from_day > date.max - timedelta(days=days - 1):
            raise BookingValidationError("Date range exceeds supported calendar")
        entries = []
        for offset in range(days):
            date_value = from_day + timedelta(days=offset)
            starts = await slots(db, clinic_id, config, date_value, now, duration_minutes, selected)
            entries.append(
                {"date": date_value.isoformat(), "starts": [start.isoformat() for start in starts]}
            )
        return {"days": entries, "slot_minutes": config.slot_minutes}

    @staticmethod
    async def create_request(db: AsyncSession, clinic_id: UUID, data: RequestInput) -> dict:
        config = await BookingService.public_settings(db, clinic_id)
        # The clinic lock also makes the contact quota check atomic for this clinic.
        await lock_clinic(db, clinic_id)
        # Settings may have changed while waiting for the clinic lock.
        await db.refresh(config)
        now = datetime.now(UTC)
        email = str(data.contact_email).strip().lower()
        recent = await db.scalar(
            select(func.count())
            .select_from(BookingRequest)
            .where(
                BookingRequest.clinic_id == clinic_id,
                BookingRequest.contact_email == email,
                BookingRequest.created_at > now - timedelta(hours=1),
            )
        )
        if recent >= 3:
            raise BookingRateLimitedError("Too many requests")
        require_confirmation = config.require_email_confirmation
        token = secrets.token_urlsafe(32) if require_confirmation else None
        start = data.start_time.astimezone(UTC)
        item = BookingRequest(
            clinic_id=clinic_id,
            professional_id=config.professional_id,
            start_time=start,
            end_time=start + timedelta(minutes=config.slot_minutes),
            status="pending_confirmation" if token else "confirmed",
            contact_name=data.contact_name,
            contact_first_name=data.contact_first_name,
            contact_last_name=data.contact_last_name,
            contact_email=email,
            contact_phone=data.contact_phone,
            existing_patient=data.existing_patient if config.ask_existing_patient else None,
            comment=data.comment if config.allow_comment else None,
            reason=data.reason,
            language=data.language if "language" in data.model_fields_set else None,
            # Non-null by design. Only pending holds use the deadline.
            confirmation_deadline=now + timedelta(minutes=config.confirmation_minutes)
            if token
            else now,
            token_hash=digest(token) if token else None,
        )
        await reserve(db, clinic_id, config, item, now)
        if token is None:
            phone = await _queue_email(
                db, clinic_id, item, "booking_received", locale=data.language
            )
            await _queue_staff_alerts(db, clinic_id, config, item)
            return {"status": item.status, "message": "Request received.", "clinic_phone": phone}
        hours = _confirmation_hours(config.confirmation_minutes)
        # The client-side confirmation page must consume the fragment explicitly.
        await _queue_email(
            db,
            clinic_id,
            item,
            "booking_confirmation",
            locale=data.language,
            confirm_url=f"{config.public_url}#token={token}",
            expires_minutes=config.confirmation_minutes,
            expires_hours=hours,
        )
        return {
            "status": item.status,
            "message": "Your confirmation email has been queued.",
            "confirmation_minutes": config.confirmation_minutes,
            "confirmation_hours": hours,
        }

    @staticmethod
    async def integration_secret(db: AsyncSession, clinic_id: UUID) -> str | None:
        """The clinic's signing secret in clear, or None while the entry is closed."""
        config = await db.get(BookingSettings, clinic_id)
        if config is None or not config.integration_secret_encrypted:
            return None
        return decrypt_password(config.integration_secret_encrypted)

    @staticmethod
    async def has_integration_secret(db: AsyncSession, clinic_id: UUID) -> bool:
        config = await db.get(BookingSettings, clinic_id)
        return bool(config and config.integration_secret_encrypted)

    @staticmethod
    async def rotate_integration_secret(db: AsyncSession, clinic_id: UUID) -> str:
        """Generate (or replace) the signing secret; the clear value is returned once."""
        await lock_clinic(db, clinic_id)
        config = await db.get(BookingSettings, clinic_id)
        if config is None:
            raise BookingConflictError("Save booking settings first")
        plaintext = INTEGRATION_SECRET_PREFIX + secrets.token_urlsafe(32)
        config.integration_secret_encrypted = encrypt_password(plaintext)
        await db.flush()
        return plaintext

    @staticmethod
    async def revoke_integration_secret(db: AsyncSession, clinic_id: UUID) -> None:
        """Close the integration entry; requests already received are kept."""
        await lock_clinic(db, clinic_id)
        config = await db.get(BookingSettings, clinic_id)
        if config:
            config.integration_secret_encrypted = None
            await db.flush()

    @staticmethod
    async def create_integration_request(
        db: AsyncSession, clinic_id: UUID, data: IntegrationRequestInput
    ) -> tuple[BookingRequest, bool]:
        """Store a request an authenticated integration took on the clinic's behalf.

        Same rules as the public form (``reserve``), but the integration already
        confirmed with the person: no captcha, no confirmation email, and the
        request is ``confirmed`` at once so it reaches the inbox. Returns the
        request and whether this call created it: a retry with the same
        ``external_ref`` returns the stored request and creates nothing.
        """
        config = await db.get(BookingSettings, clinic_id)
        if config is None:
            raise BookingNotFoundError("Integration not configured")
        # The clinic lock makes the reference lookup and the reservation atomic.
        await lock_clinic(db, clinic_id)
        now = datetime.now(UTC)
        start = data.start_time.astimezone(UTC)
        existing = await db.scalar(
            select(BookingRequest).where(
                BookingRequest.clinic_id == clinic_id,
                BookingRequest.external_ref == data.external_ref,
            )
        )
        email = str(data.contact_email).strip().lower() if data.contact_email else None
        if existing is not None:
            # Retention erases the contact data of an old accepted request; name and
            # phone are required here, so both empty means erased, not different.
            erased = existing.contact_name is None and existing.contact_phone is None
            if (
                existing.start_time != start
                or existing.reason != data.reason
                or existing.source != data.source
                or (
                    not erased
                    and (
                        existing.contact_name != data.contact_name
                        or existing.contact_phone != data.contact_phone
                        or existing.contact_email != email
                        or existing.language != data.language
                    )
                )
            ):
                raise BookingConflictError("external_ref was already used with different data")
            return existing, False
        item = BookingRequest(
            clinic_id=clinic_id,
            professional_id=config.professional_id,
            start_time=start,
            end_time=start + timedelta(minutes=config.slot_minutes),
            status="confirmed",
            contact_name=data.contact_name,
            contact_email=email,
            contact_phone=data.contact_phone,
            reason=data.reason,
            language=data.language,
            # Never pending: the column is NOT NULL, so it records the arrival.
            confirmation_deadline=now,
            source=data.source,
            external_ref=data.external_ref,
        )
        await reserve(db, clinic_id, config, item, now)
        await _queue_staff_alerts(db, clinic_id, config, item)
        return item, True

    @staticmethod
    async def confirm(db: AsyncSession, clinic_id: UUID, token: str) -> dict:
        config = await BookingService.public_settings(db, clinic_id)
        await lock_clinic(db, clinic_id)
        item = await _locked_request(db, clinic_id, BookingRequest.token_hash == digest(token))
        now = datetime.now(UTC)
        if (
            item is None
            or item.status != "pending_confirmation"
            or item.confirmation_deadline <= now
            or item.start_time <= now
        ):
            raise BookingGoneError("Confirmation link expired or invalid")
        if await occupied(
            db,
            clinic_id,
            item.start_time - timedelta(minutes=item.buffer_before),
            item.end_time + timedelta(minutes=item.buffer_after),
            now,
            professional_id=item.professional_id,
            exclude=item.id,
        ):
            raise BookingConflictError(SLOT_OCCUPIED)
        item.status = "confirmed"
        item.token_hash = None
        await db.flush()
        await _queue_staff_alerts(db, clinic_id, config, item)
        return {
            "status": "confirmed",
            "start_time": item.start_time.isoformat(),
            "timezone": await ClinicHoursService.get_clinic_timezone(db, clinic_id),
        }

    @staticmethod
    async def count_confirmed(db: AsyncSession, clinic_id: UUID) -> int:
        total = await db.scalar(
            select(func.count())
            .select_from(BookingRequest)
            .where(
                BookingRequest.clinic_id == clinic_id,
                confirmed_is_live(datetime.now(UTC)),
            )
        )
        return total or 0

    @staticmethod
    async def list_requests(
        db: AsyncSession, clinic_id: UUID, page: int, status: str = "pending"
    ) -> tuple[list[dict], int]:
        """Pending inbox rows (``pending``) or the handled history, newest decision first."""
        now = datetime.now(UTC)
        if status == "pending":
            where = inbox_pending(now)
            order = (BookingRequest.start_time,)
        else:
            where = handled_filter(status, now)
            order = (decision_time().desc(),)
        total = await db.scalar(
            select(func.count())
            .select_from(BookingRequest)
            .where(BookingRequest.clinic_id == clinic_id, where)
        )
        result = await db.execute(
            select(
                BookingRequest,
                decision_time(),
                User.first_name,
                User.last_name,
                Appointment.start_time,
                Replaced.start_time,
            )
            .outerjoin(User, User.id == BookingRequest.decided_by)
            .outerjoin(
                Replaced,
                and_(
                    Replaced.id == BookingRequest.replaces_appointment_id,
                    Replaced.clinic_id == clinic_id,
                ),
            )
            # An accepted request may have been booked at another time (#1619):
            # the history shows and links the appointment's time.
            .outerjoin(
                Appointment,
                and_(
                    Appointment.id == BookingRequest.appointment_id,
                    Appointment.clinic_id == clinic_id,
                ),
            )
            .where(BookingRequest.clinic_id == clinic_id, where)
            .order_by(*order, BookingRequest.id)
            .offset((page - 1) * PAGE_SIZE)
            .limit(PAGE_SIZE)
        )
        config = await db.get(BookingSettings, clinic_id)
        items = []
        for row, decided_at, first_name, last_name, booked_at, replaced_at in result.all():
            reason = find_reason(config, row.reason, active=False) if config else None
            minutes = int((row.end_time - row.start_time).total_seconds() / 60)
            handled = status != "pending"
            decider = " ".join(part for part in (first_name, last_name) if part)
            items.append(
                {
                    "id": row.id,
                    "status": "expired" if status == "expired" else row.status,
                    "start_time": row.start_time,
                    "end_time": row.end_time,
                    "contact_name": row.contact_name,
                    "contact_first_name": row.contact_first_name,
                    "contact_last_name": row.contact_last_name,
                    "professional_id": row.professional_id,
                    "existing_patient": row.existing_patient,
                    "comment": row.comment,
                    "contact_email": row.contact_email,
                    "contact_phone": row.contact_phone,
                    "reason": row.reason,
                    "reason_name_es": reason["name_es"] if reason else row.reason,
                    "reason_name_en": reason["name_en"] if reason else row.reason,
                    "default_duration_minutes": reason["duration_minutes"] if reason else minutes,
                    "source": row.source,
                    "decided_at": decided_at if handled else None,
                    "decided_by_name": (decider or None) if handled else None,
                    "rejection_message": row.rejection_message if handled else None,
                    "appointment_id": row.appointment_id if handled else None,
                    "appointment_start_time": booked_at if handled else None,
                    "replaces_appointment_id": row.replaces_appointment_id,
                    "replaces_start_time": replaced_at,
                    "patient_id": row.patient_id,
                }
            )
        return items, total or 0

    @staticmethod
    async def patient_suggestions(db: AsyncSession, clinic_id: UUID, request_id: UUID):
        row = await db.scalar(
            select(BookingRequest).where(
                BookingRequest.id == request_id, BookingRequest.clinic_id == clinic_id
            )
        )
        if row is None:
            raise BookingNotFoundError("Request not found")
        email_match = (
            func.lower(Patient.email) == row.contact_email.strip().lower()
            if row.contact_email and row.contact_email.strip()
            else None
        )
        phone = re.sub(r"\D", "", row.contact_phone or "")
        phone_match = None
        if phone:
            patient_phone = func.regexp_replace(Patient.phone, "[^0-9]", "", "g")
            phone_match = or_(
                patient_phone == phone,
                and_(
                    func.length(patient_phone) >= 9,
                    len(phone) >= 9,
                    func.right(patient_phone, func.least(func.length(patient_phone), len(phone)))
                    == func.right(phone, func.least(func.length(patient_phone), len(phone))),
                ),
            )
        matches = [match for match in (email_match, phone_match) if match is not None]
        base = select(Patient).where(Patient.clinic_id == clinic_id, Patient.status != "archived")
        order = (Patient.first_name, Patient.last_name, Patient.id)
        if matches:
            priority = case((email_match, 0), else_=1) if email_match is not None else literal(1)
            reason = (
                case((email_match, "email"), else_="phone")
                if email_match is not None
                else literal("phone")
            )
            result = await db.execute(
                select(Patient, reason.label("match_reason"))
                .where(Patient.clinic_id == clinic_id, Patient.status != "archived", or_(*matches))
                .order_by(priority, *order)
                .limit(10)
            )
            patients = result.all()
            if patients:
                return [(patient, match_reason) for patient, match_reason in patients]
        first_name = (row.contact_first_name or "").strip().lower()
        last_name = (row.contact_last_name or "").strip().lower()
        if not first_name or not last_name:
            return []
        patient_last_name = func.lower(func.trim(Patient.last_name))
        patients = (
            await db.scalars(
                base.where(
                    func.lower(func.trim(Patient.first_name)) == first_name,
                    or_(
                        patient_last_name == last_name,
                        patient_last_name.startswith(last_name + " ", autoescape=True),
                    ),
                )
                .order_by(*order)
                .limit(10)
            )
        ).all()
        return [(patient, "name") for patient in patients]

    @staticmethod
    async def staff_slots(
        db: AsyncSession,
        clinic_id: UUID,
        request_id: UUID,
        *,
        professional_id: UUID,
        cabinet_id: UUID | None,
        duration_minutes: int,
        from_day: date,
        days: int,
    ) -> list[datetime]:
        """Free start times reception can offer for this request, for the calendar.

        Opening hours and absences of the chosen professional, minus their
        appointments, the appointments in the chosen cabinet and the other live
        holds, with this request's buffers. The public booking window, notice and
        quotas do not apply: reception decides here.
        """
        row = await db.scalar(
            select(BookingRequest).where(
                BookingRequest.id == request_id, BookingRequest.clinic_id == clinic_id
            )
        )
        if row is None:
            raise BookingNotFoundError("Request not found")
        if not await bookable_professional(db, clinic_id, professional_id):
            raise BookingValidationError("Invalid professional")
        if cabinet_id:
            cabinet = await CabinetService.get_cabinet(db, clinic_id, cabinet_id)
            if not cabinet or not cabinet.is_active:
                raise BookingValidationError("Invalid cabinet")
        now = datetime.now(UTC)
        _, ranges = await AvailabilityService.resolve(
            db,
            clinic_id,
            from_day,
            from_day + timedelta(days=days - 1),
            professional_id=professional_id,
        )
        windows = [window for window in ranges if window.state == "open"]
        if not windows:
            return []
        config = await db.get(BookingSettings, clinic_id)
        step = timedelta(minutes=(config.slot_minutes if config else None) or 15)
        duration = timedelta(minutes=duration_minutes)
        before = timedelta(minutes=row.buffer_before)
        after = timedelta(minutes=row.buffer_after)
        start = min(window.start for window in windows)
        end = max(window.end for window in windows)
        reach = timedelta(hours=8)
        resources = [Appointment.professional_id == professional_id]
        if cabinet_id is not None:
            resources.append(Appointment.cabinet_id == cabinet_id)
        appointments = (
            await db.execute(
                select(
                    Appointment.start_time,
                    Appointment.end_time,
                    func.coalesce(BookingRequest.buffer_before, 0),
                    func.coalesce(BookingRequest.buffer_after, 0),
                )
                .outerjoin(
                    BookingRequest,
                    and_(
                        BookingRequest.appointment_id == Appointment.id,
                        BookingRequest.status == "accepted",
                    ),
                )
                .where(
                    Appointment.clinic_id == clinic_id,
                    Appointment.status.in_(ACTIVE),
                    or_(*resources),
                    Appointment.start_time < end + after + reach,
                    Appointment.end_time > start - before - reach,
                )
            )
        ).all()
        holds = (
            await db.execute(
                select(
                    BookingRequest.start_time,
                    BookingRequest.end_time,
                    BookingRequest.buffer_before,
                    BookingRequest.buffer_after,
                ).where(
                    BookingRequest.clinic_id == clinic_id,
                    BookingRequest.id != row.id,
                    BookingRequest.professional_id == professional_id,
                    live_hold(now),
                    BookingRequest.start_time < end + after + reach,
                    BookingRequest.end_time > start - before - reach,
                )
            )
        ).all()
        busy = [
            (begin - timedelta(minutes=pre), finish + timedelta(minutes=post))
            for begin, finish, pre, post in (*appointments, *holds)
        ]
        result = []
        for window in windows:
            cursor = window.start.astimezone(UTC)
            stop = window.end.astimezone(UTC)
            while cursor + duration <= stop:
                if cursor > now and not any(
                    begin < cursor + duration + after and finish > cursor - before
                    for begin, finish in busy
                ):
                    result.append(cursor)
                cursor += step
        return result

    @staticmethod
    async def accept(db: AsyncSession, ctx, request_id: UUID, data: AcceptInput) -> dict:
        for permission in ("agenda.appointments.write", "patients.write"):
            if not await has_permission_for(db, ctx.clinic_id, ctx.role, permission):
                raise BookingForbiddenError(f"Permission denied: {permission}")
        await lock_clinic(db, ctx.clinic_id)
        row = await _locked_request(db, ctx.clinic_id, BookingRequest.id == request_id)
        now = datetime.now(UTC)
        if row is None:
            raise BookingNotFoundError("Request not found")
        if row.status != "confirmed" or row.start_time + CONFIRMED_GRACE <= now:
            raise BookingConflictError("Request cannot be accepted")
        if row.start_time <= now and data.start_time is None:
            raise BookingValidationError(
                "Requested time has passed; choose a new time in the future"
            )
        if not await bookable_professional(db, ctx.clinic_id, data.professional_id):
            raise BookingValidationError("Invalid professional")
        if data.cabinet_id:
            cabinet = await CabinetService.get_cabinet(db, ctx.clinic_id, data.cabinet_id)
            if not cabinet or not cabinet.is_active:
                raise BookingValidationError("Invalid cabinet")
        # Reception may have agreed another time with the patient (#1614, #1630).
        # The request keeps the slot that was asked for; the appointment holds the
        # final one, and its notifications and quotas follow the appointment.
        start_time = data.start_time or row.start_time
        if start_time <= now:
            raise BookingValidationError("Choose a time in the future")
        end_time = start_time + timedelta(minutes=data.duration_minutes)
        # Reception may choose another professional or a cabinet: check those
        # resources, not the configured one. This request's own hold is excluded
        # (and so is released when the time changes).
        if await occupied(
            db,
            ctx.clinic_id,
            start_time - timedelta(minutes=row.buffer_before),
            end_time + timedelta(minutes=row.buffer_after),
            now,
            professional_id=data.professional_id,
            cabinet_id=data.cabinet_id,
            exclude=row.id,
        ):
            raise BookingConflictError(SLOT_OCCUPIED)
        if data.patient_id:
            if not await AppointmentService.validate_patient_access(
                db, ctx.clinic_id, data.patient_id
            ):
                raise BookingNotFoundError("Patient not found")
            patient_id = data.patient_id
        elif row.replaces_appointment_id and row.patient_id:
            # A change request already knows the patient (signed link, #1727).
            patient_id = row.patient_id
        else:
            # Same rule as PatientCreate/PatientUpdate: a patient created here
            # without a surname could not be edited afterwards (#1044).
            if not data.first_name or not data.last_name:
                raise BookingValidationError("Enter a first name and a surname")
            patient = await PatientService.create_patient(
                db,
                ctx.clinic_id,
                {
                    "first_name": data.first_name,
                    "last_name": data.last_name,
                    "email": (str(data.email) if data.email else None)
                    if "email" in data.model_fields_set
                    else row.contact_email,
                    "phone": data.phone if "phone" in data.model_fields_set else row.contact_phone,
                    **({"preferred_language": row.language} if row.language else {}),
                },
                send_welcome=False,
            )
            patient_id = patient.id
            if row.language:
                # The new patient keeps the language they booked in: the
                # appointment confirmation queued below reads this (#1764).
                prefs = await NotificationService.get_or_create_patient_preferences(
                    db, ctx.clinic_id, patient_id, commit=False
                )
                prefs.preferred_locale = row.language
                await db.flush()
        try:
            appt = await AppointmentService.create_appointment(
                db,
                ctx.clinic_id,
                {
                    "patient_id": patient_id,
                    "professional_id": data.professional_id,
                    "cabinet_id": data.cabinet_id,
                    "start_time": start_time,
                    "end_time": end_time,
                },
                created_by=ctx.user_id,
            )
        except PatientNotFoundError as exc:
            # A change request whose patient was archived in the meantime.
            raise BookingNotFoundError(str(exc)) from exc
        except IntegrityError as exc:
            raise BookingConflictError(SLOT_OCCUPIED) from exc
        if row.replaces_appointment_id:
            # Same transaction as the new appointment: either both happen or neither.
            await BookingService._cancel_replaced(db, ctx, row, patient_id)
        row.status = "accepted"
        row.end_time = row.start_time + timedelta(minutes=data.duration_minutes)
        row.decided_at = now
        row.decided_by = ctx.user_id
        row.patient_id = patient_id
        row.appointment_id = appt.id
        await db.flush()
        return {"status": "accepted", "appointment_id": appt.id}

    @staticmethod
    async def reject(db: AsyncSession, ctx, request_id: UUID, data: RejectInput) -> str:
        await lock_clinic(db, ctx.clinic_id)
        row = await _locked_request(db, ctx.clinic_id, BookingRequest.id == request_id)
        if row is None:
            raise BookingNotFoundError("Request not found")
        now = datetime.now(UTC)
        if (
            row.status not in ("pending_confirmation", "confirmed")
            or row.status == "pending_confirmation"
            and row.confirmation_deadline <= now
            or row.status == "confirmed"
            and row.start_time + CONFIRMED_GRACE <= now
        ):
            raise BookingConflictError("Request expired or already decided")
        if row.contact_email:
            await _queue_email(
                db,
                ctx.clinic_id,
                row,
                "booking_rejection",
                locale=row.language,
                rejection_message=data.message,
            )
        row.status = "rejected"
        row.decided_at = now
        row.decided_by = ctx.user_id
        row.token_hash = None
        row.rejection_message = data.message
        await db.flush()
        return "rejected"

    @staticmethod
    async def _cancel_replaced(
        db: AsyncSession, ctx, row: BookingRequest, patient_id: UUID
    ) -> None:
        old = await db.scalar(
            select(Appointment)
            .where(
                Appointment.id == row.replaces_appointment_id,
                Appointment.clinic_id == ctx.clinic_id,
                Appointment.patient_id == patient_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if old is None or old.status not in manage.MANAGEABLE:
            # Already cancelled, moved on or attended: nothing left to replace.
            return
        try:
            await AppointmentService.transition(
                db, old, "cancelled", changed_by=ctx.user_id, note=manage.NOTE_REPLACED
            )
        except InvalidTransitionError:
            return

    # -- patient "manage my appointment" links (#1727) -----------------------

    @staticmethod
    async def _manage_target(
        db: AsyncSession, clinic_id: UUID, token: str
    ) -> tuple[BookingSettings, Appointment, bool]:
        """Resolve a link token to its appointment; ``late`` when inside the notice window.

        Every failure answers alike (404 or 410) so a link reveals nothing.
        """
        config = await db.get(BookingSettings, clinic_id)
        if (
            config is None
            or not config.enabled
            or not config.manage_links_enabled
            or not config.public_url
        ):
            raise BookingNotFoundError("Not available")
        try:
            appointment_id, version = manage.verify(token, clinic_id)
        except manage.ManageLinkError as exc:
            raise BookingGoneError("This link is no longer valid") from exc
        appointment = await db.scalar(
            select(Appointment).where(
                Appointment.id == appointment_id, Appointment.clinic_id == clinic_id
            )
        )
        now = datetime.now(UTC)
        if (
            appointment is None
            or appointment.status not in manage.MANAGEABLE
            or manage.appointment_version(appointment.start_time) != version
            or appointment.start_time <= now
        ):
            raise BookingGoneError("This link is no longer valid")
        late = now >= appointment.start_time - timedelta(hours=config.manage_min_notice_hours)
        return config, appointment, late

    @staticmethod
    def _manage_reason(config: BookingSettings, appointment: Appointment) -> dict | None:
        """The active visit reason whose length fits the existing appointment."""
        minutes = int((appointment.end_time - appointment.start_time).total_seconds() / 60)
        fitting = [
            reason
            for reason in config.reasons
            if reason.get("active", True) and reason["duration_minutes"] >= minutes
        ]
        return min(fitting, key=lambda reason: reason["duration_minutes"]) if fitting else None

    @staticmethod
    async def manage_meta(
        db: AsyncSession, clinic_id: UUID, token: str, language: str | None = None
    ) -> dict:
        config, appointment, late = await BookingService._manage_target(db, clinic_id, token)
        clinic = await db.get(Clinic, clinic_id)
        reason = BookingService._manage_reason(config, appointment)
        # v1 books for one configured professional: another professional's
        # visit can only be changed by phone.
        can_change = (
            not late
            and reason is not None
            and appointment.professional_id == config.professional_id
            and await bookable_professional(db, clinic_id, config.professional_id)
        )
        calendar_enabled = bool(
            await db.scalar(
                select(literal(True))
                .select_from(ClinicNotificationSettings)
                .where(
                    ClinicNotificationSettings.clinic_id == clinic_id,
                    ClinicNotificationSettings.settings.contains(
                        {"appointment_calendar": {"enabled": True}}
                    ),
                )
            )
        )
        calendar = None
        if clinic and calendar_enabled:
            event = build_patient_calendar(appointment, clinic, (language or "en").lower())
            calendar = {"content": event.content, "google_url": event.google_url}
        return {
            "clinic_name": clinic.name if clinic else "",
            "clinic_phone": clinic.phone if clinic else None,
            "start_time": appointment.start_time,
            "end_time": appointment.end_time,
            "timezone": await ClinicHoursService.get_clinic_timezone(db, clinic_id),
            "status": "late" if late else "open",
            "can_cancel": not late,
            "can_change": can_change,
            "reason": reason["id"] if can_change else None,
            "slot_minutes": config.slot_minutes if can_change else None,
            "calendar": calendar,
        }

    @staticmethod
    async def manage_cancel(db: AsyncSession, clinic_id: UUID, token: str) -> dict:
        await lock_clinic(db, clinic_id)
        _, appointment, late = await BookingService._manage_target(db, clinic_id, token)
        if late:
            raise BookingConflictError("Too close to the appointment")
        try:
            await AppointmentService.transition(
                db, appointment, "cancelled", note=manage.NOTE_PATIENT_CANCEL
            )
        except InvalidTransitionError as exc:
            raise BookingGoneError("This link is no longer valid") from exc
        return {"status": "cancelled"}

    @staticmethod
    async def manage_change(db: AsyncSession, clinic_id: UUID, data) -> dict:
        """Ask for another slot. The current appointment is left untouched."""
        await lock_clinic(db, clinic_id)
        config, appointment, late = await BookingService._manage_target(db, clinic_id, data.token)
        reason = BookingService._manage_reason(config, appointment)
        patient = await db.get(Patient, appointment.patient_id) if appointment.patient_id else None
        if (
            late
            or reason is None
            or appointment.professional_id != config.professional_id
            or patient is None
            or patient.clinic_id != clinic_id
            or not patient.email
        ):
            raise BookingConflictError("This appointment cannot be changed online")
        now = datetime.now(UTC)
        # A newer request supersedes an earlier one for the same appointment.
        previous = (
            await db.scalars(
                select(BookingRequest).where(
                    BookingRequest.clinic_id == clinic_id,
                    BookingRequest.replaces_appointment_id == appointment.id,
                    BookingRequest.status == "confirmed",
                )
            )
        ).all()
        for old in previous:
            old.status = "expired"
            old.decided_at = now
        start = data.start_time.astimezone(UTC)
        item = BookingRequest(
            clinic_id=clinic_id,
            professional_id=config.professional_id,
            start_time=start,
            end_time=start + timedelta(minutes=reason["duration_minutes"]),
            # The signed link already proves the patient controls this mailbox.
            status="confirmed",
            contact_name=f"{patient.first_name} {patient.last_name}".strip(),
            contact_first_name=patient.first_name,
            contact_last_name=patient.last_name,
            contact_email=patient.email.strip().lower(),
            contact_phone=patient.phone,
            reason=reason["id"],
            confirmation_deadline=now,
            patient_id=patient.id,
            replaces_appointment_id=appointment.id,
            language=data.language,
        )
        await reserve(db, clinic_id, config, item, now)
        await _queue_staff_alerts(db, clinic_id, config, item)
        return {
            "status": "requested",
            "start_time": item.start_time.isoformat(),
            "timezone": await ClinicHoursService.get_clinic_timezone(db, clinic_id),
        }

    @staticmethod
    async def appointment_links(db: AsyncSession, appointment: Appointment) -> dict[str, str]:
        """URLs for the patient emails, or ``{}`` when links are off or no longer useful."""
        config = await db.get(BookingSettings, appointment.clinic_id)
        if (
            config is None
            or not config.enabled
            or not config.manage_links_enabled
            or not config.public_url
            or appointment.status not in manage.MANAGEABLE
            or datetime.now(UTC)
            >= appointment.start_time - timedelta(hours=config.manage_min_notice_hours)
        ):
            return {}
        token = manage.mint(appointment.clinic_id, appointment.id, appointment.start_time)
        if token is None:
            return {}
        return {
            "appointment_cancel_url": manage.build_url(
                config.public_url, appointment.clinic_id, token, "cancel"
            ),
            "appointment_change_url": manage.build_url(
                config.public_url, appointment.clinic_id, token, "change"
            ),
        }
