"""Queue recall reminders through the notifications gateway."""

from __future__ import annotations

import logging
from datetime import datetime
from uuid import UUID

from babel import UnknownLocaleError
from babel.dates import format_skeleton
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.notifications.gateway import NotificationGateway
from app.modules.notifications.service import NotificationService
from app.modules.patients.models import Patient

from .reason_labels import reason_label

logger = logging.getLogger(__name__)


def _humanize_due_month(due_month: str | None, locale: str = "en") -> str | None:
    """``2026-09-01`` → "September 2026" / "septiembre de 2026" / … (#975).

    ``strftime("%B")`` only ever spoke English, so every non-English
    template printed an English month. Babel wants ``pt_BR``, not the
    ``pt-BR`` tag the app stores (#1135).
    """
    if not due_month:
        return None
    try:
        day = datetime.strptime(due_month, "%Y-%m-%d").date()
    except ValueError:
        return due_month
    try:
        return format_skeleton("yMMMM", day, locale=locale.replace("-", "_"))
    except (UnknownLocaleError, ValueError):
        return day.strftime("%B %Y")


async def _message_locale(db: AsyncSession, clinic_id: UUID, patient_id: UUID) -> str:
    """The locale the gateway renders this patient's message in: the
    patient's preference, else the clinic's communication language."""
    from app.modules.notifications.models import NotificationPreference
    from app.modules.notifications.service import resolve_clinic_communication_locale

    preferred = await db.scalar(
        select(NotificationPreference.preferred_locale).where(
            NotificationPreference.clinic_id == clinic_id,
            NotificationPreference.patient_id == patient_id,
        )
    )
    return preferred or await resolve_clinic_communication_locale(db, clinic_id)


async def _on_recall_created(payload: dict, *, db: AsyncSession) -> None:
    """Handle recall.created.

    Transactional (ADR 0019): queues the reminder on the publisher's
    session. Nothing is sent here — the outbox tick owns the network
    I/O — so a rolled-back request queues nothing, and the rows this
    reads are the publisher's own (issue #183).
    """
    clinic_id = UUID(payload["clinic_id"])
    patient_id = UUID(payload["patient_id"])
    recall_id = payload["recall_id"]

    async with db.begin_nested():
        settings = await NotificationService.get_clinic_settings(db, clinic_id)
        if (
            settings
            and settings.settings.get("recall_reminder", {}).get("recall_mode") == "before_due"
        ):
            return

        result = await db.execute(
            select(Patient).where(Patient.id == patient_id, Patient.clinic_id == clinic_id)
        )
        patient = result.scalar_one_or_none()
        if not patient:
            logger.error(f"Patient not found for recall reminder: {patient_id}")
            return

        clinic = await db.scalar(select(Clinic).where(Clinic.id == clinic_id))
        if clinic is None:
            return

        await enqueue_reminder(
            db,
            clinic,
            patient,
            payload.get("due_month"),
            dedup_key=f"recall_reminder:{recall_id}",
            reason=payload.get("reason"),
            triggered_by_event="recall.created",
        )


async def enqueue_reminder(
    db: AsyncSession,
    clinic: Clinic,
    patient: Patient,
    due_month: str | None,
    *,
    dedup_key: str,
    reason: str | None = None,
    triggered_by_event: str | None = None,
) -> None:
    """Share the localized context. Scheduled reminders omit the clinical reason."""
    locale = await _message_locale(db, patient.clinic_id, patient.id)
    await NotificationGateway.enqueue(
        db=db,
        clinic_id=patient.clinic_id,
        notification_type="recall_reminder",
        context={
            "patient_name": f"{patient.first_name} {patient.last_name}",
            "clinic_name": clinic.name,
            "clinic_phone": clinic.phone,
            "clinic_address": clinic.address,
            "reason": reason_label(reason, locale) if triggered_by_event else "",
            "due_month": _humanize_due_month(due_month, locale),
        },
        patient_id=patient.id,
        triggered_by_event=triggered_by_event,
        dedup_key=dedup_key,
    )
