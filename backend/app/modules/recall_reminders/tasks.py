"""Hourly sweep for clinics that opted into reminders before the due date."""

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.core.utils.dates import clinic_zone
from app.database import async_session_maker
from app.modules.notifications.models import ClinicNotificationSettings, CommunicationMessage
from app.modules.notifications.service import NotificationService
from app.modules.patients.models import Patient
from app.modules.recalls.models import Recall

from .handlers import enqueue_reminder

logger = logging.getLogger(__name__)
CATCH_UP_DAYS = 7


async def send_recall_reminders(now: datetime | None = None) -> None:
    """Process each clinic during its local 09:00 hour, independently of server TZ."""
    now = now or datetime.now(UTC)
    async with async_session_maker() as db:
        mode = ClinicNotificationSettings.settings["recall_reminder"]["recall_mode"]
        clinics = await db.execute(
            select(Clinic.id, Clinic.timezone)
            .join(ClinicNotificationSettings, ClinicNotificationSettings.clinic_id == Clinic.id)
            .where(mode.as_string() == "before_due")
        )

    for clinic_id, timezone in clinics:
        local_now = now.astimezone(clinic_zone(timezone))
        if local_now.hour != 9:
            continue
        try:
            async with async_session_maker() as db, db.begin():
                await _remind_clinic(db, clinic_id, local_now)
        except Exception:
            logger.exception("Recall reminder sweep failed for clinic %s", clinic_id)


async def _remind_clinic(db: AsyncSession, clinic_id: UUID, local_now: datetime) -> None:
    settings = await NotificationService.get_clinic_settings(db, clinic_id)
    config = settings.settings.get("recall_reminder", {}) if settings else {}
    if (
        config.get("recall_mode") != "before_due"
        or not config.get("enabled", True)
        or not config.get("auto_send", True)
    ):
        return
    days = config.get("days_before", 14)
    if type(days) is not int or not 1 <= days <= 60:
        logger.warning("Invalid recall lead time for clinic %s", clinic_id)
        return

    today = local_now.date()
    last_due = today + timedelta(days=days)
    earliest = today - timedelta(days=CATCH_UP_DAYS)
    due = func.coalesce(Recall.due_date, Recall.due_month)
    # A recent creation or edit also reopens the catch-up window.
    # Compare creation instants against local midnight, including DST changes.
    cutoff = datetime.combine(earliest, datetime.min.time(), tzinfo=local_now.tzinfo)
    candidates = await db.execute(
        select(Recall, Patient)
        .join(Patient, Patient.id == Recall.patient_id)
        .where(
            Recall.clinic_id == clinic_id,
            Patient.clinic_id == clinic_id,
            Recall.status.in_(("pending", "contacted_no_answer")),
            Recall.linked_appointment_id.is_(None),
            Patient.status != "archived",
            Patient.do_not_contact.is_(False),
            or_(
                Recall.due_date.between(today, last_due),
                and_(
                    Recall.due_date.is_(None),
                    Recall.due_month.between(today.replace(day=1), last_due),
                ),
            ),
            or_(
                due >= earliest + timedelta(days=days),
                Recall.created_at >= cutoff,
                Recall.updated_at >= cutoff,
            ),
        )
        .with_for_update(of=Recall, skip_locked=True)
        .execution_options(populate_existing=True)
    )
    clinic = await db.scalar(select(Clinic).where(Clinic.id == clinic_id))
    if clinic is None:
        return
    for recall, patient in candidates:
        try:
            async with db.begin_nested():
                if await _recent_creation_notice(db, clinic_id, recall.id, local_now):
                    continue
                month = recall.due_month.isoformat()
                await enqueue_reminder(
                    db,
                    clinic,
                    patient,
                    month,
                    dedup_key=f"recall_reminder_due:{recall.id}:{month}",
                )
        except Exception:
            logger.exception("Could not queue recall reminder for clinic %s", clinic_id)


async def _recent_creation_notice(
    db: AsyncSession, clinic_id: UUID, recall_id: UUID, now: datetime
) -> bool:
    cutoff = now.astimezone(UTC) - timedelta(days=30)
    return bool(
        await db.scalar(
            select(CommunicationMessage.id).where(
                CommunicationMessage.clinic_id == clinic_id,
                CommunicationMessage.dedup_key == f"recall_reminder:{recall_id}",
                CommunicationMessage.status != "skipped",
                or_(
                    CommunicationMessage.created_at >= cutoff,
                    CommunicationMessage.sent_at >= cutoff,
                ),
            )
        )
    )
