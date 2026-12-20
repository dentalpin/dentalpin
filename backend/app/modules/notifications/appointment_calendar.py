"""Generate calendar data only at email delivery, including outbox retries."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.agenda.ics import PatientCalendar, build_patient_calendar
from app.modules.agenda.models import Appointment

from .models import ClinicNotificationSettings
from .service import APPOINTMENT_NOTIFICATION_TYPES, appointment_when_context


async def prepare_calendar(
    db: AsyncSession,
    clinic_id: UUID,
    patient_id: UUID | None,
    key: str,
    locale: str,
    context: dict,
) -> PatientCalendar | None:
    """Enrich a *copy* of the render context. Never trust a caller-supplied link."""
    context.pop("calendar_google_url", None)
    if key not in APPOINTMENT_NOTIFICATION_TYPES or patient_id is None:
        return None
    try:
        appointment_id = UUID(str(context.get("appointment_id")))
    except ValueError:
        return None

    # The setting is an opt-in entry in the existing per-clinic JSON. Match
    # both owners again: a visit can be reassigned after enqueue.
    row = (
        await db.execute(
            select(Appointment, Clinic)
            .join(Clinic, Clinic.id == Appointment.clinic_id)
            .join(ClinicNotificationSettings, ClinicNotificationSettings.clinic_id == Clinic.id)
            .where(
                Appointment.id == appointment_id,
                Appointment.clinic_id == clinic_id,
                Appointment.patient_id == patient_id,
                ClinicNotificationSettings.settings.contains(
                    {"appointment_calendar": {"enabled": True}}
                ),
            )
            .execution_options(populate_existing=True)
        )
    ).first()
    if row is None:
        return None
    appointment, clinic = row
    if key == "appointment_cancelled":
        if appointment.status != "cancelled":
            return None
    elif appointment.status not in {"scheduled", "confirmed"}:
        return None

    event = build_patient_calendar(appointment, clinic, locale)
    # A queued email may predate a move. Its visible time must match the file.
    context.update(appointment_when_context(appointment.start_time, clinic, locale))
    if event.google_url:
        context["calendar_google_url"] = event.google_url
    return event
