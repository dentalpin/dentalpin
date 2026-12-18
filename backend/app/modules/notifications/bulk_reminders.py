"""Clinic-scoped reminder preview and preparation for Home."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth.models import Clinic
from app.database import async_session_maker
from app.modules.agenda.models import Appointment
from app.modules.patients.models import Patient

from .gateway import NotificationGateway
from .models import CommunicationMessage, NotificationPreference
from .service import NotificationService
from .tasks import enqueue_reminder

REMINDER = "appointment_reminder"


class ReminderSelection(BaseModel):
    appointment_ids: list[UUID] = Field(min_length=1, max_length=500)


class ReminderRequest(ReminderSelection):
    channels: list[Literal["email", "whatsapp"]] | None = Field(
        default=None, min_length=1, max_length=1
    )


class Contact(BaseModel):
    phone: bool
    email: bool
    whatsapp: bool


class Preview(BaseModel):
    channels: list[str]
    contacts: dict[UUID, Contact]


class ReminderResult(BaseModel):
    prepared: list[UUID]
    skipped: dict[UUID, Literal["unavailable", "duplicate", "consent", "channel"]]


async def available(db, clinic_id):
    email = await NotificationGateway._supporting_adapter(db, clinic_id, "email")
    whatsapp = await NotificationGateway._supporting_adapter(db, clinic_id, "whatsapp")
    channels = []
    smtp = await NotificationService.get_smtp_settings(db, clinic_id)
    disabled = smtp and smtp.is_active and smtp.provider == "disabled"
    if settings.EMAIL_ENABLED and email and not disabled:
        channels.append("email")
    if getattr(whatsapp, "manual_delivery", False):
        channels.append("whatsapp")
    return channels, whatsapp


async def visits(db, clinic_id, ids, *, lock=False):
    stmt = (
        select(Appointment, Patient, NotificationPreference)
        .join(Patient, Patient.id == Appointment.patient_id)
        .outerjoin(
            NotificationPreference,
            (NotificationPreference.patient_id == Patient.id)
            & (NotificationPreference.clinic_id == clinic_id),
        )
        .where(
            Appointment.id.in_(ids),
            Appointment.clinic_id == clinic_id,
            Patient.clinic_id == clinic_id,
            Appointment.status == "scheduled",
            Appointment.start_time > datetime.now(UTC),
        )
        .order_by(Appointment.id)
    )
    if lock:
        stmt = stmt.with_for_update(of=Appointment).execution_options(populate_existing=True)
    return (await db.execute(stmt)).all()


def allowed(patient, prefs, channel, *, care_without_consent: bool = False):
    if patient.do_not_contact or NotificationService.opted_out_of_type(prefs, REMINDER):
        return False
    if not NotificationService.verified_consent_allows(
        prefs, patient, channel, REMINDER, care_without_consent=care_without_consent
    ):
        return False
    if channel == "email":
        return prefs is None or prefs.email_enabled
    if channel != "whatsapp":
        return prefs is None or getattr(prefs, f"{channel}_enabled", True)
    if care_without_consent:
        return prefs is None or prefs.whatsapp_enabled
    return bool(prefs and prefs.whatsapp_enabled and prefs.whatsapp_opt_in_at)


async def preview(db, clinic_id, selection):
    channels, adapter = await available(db, clinic_id)
    clinic_settings = await NotificationService.get_clinic_settings(db, clinic_id)
    care_without_consent = bool(clinic_settings and clinic_settings.care_without_consent)
    contacts = {}
    # Keep the clinic loaded for the manual adapter's phone normalization.
    clinic = await db.get(Clinic, clinic_id)
    for visit, patient, prefs in await visits(db, clinic.id, selection.appointment_ids):
        contacts[visit.id] = Contact(
            phone=bool(patient.phone),
            email=bool(
                "email" in channels
                and patient.email
                and allowed(patient, prefs, "email", care_without_consent=care_without_consent)
            ),
            whatsapp=bool(
                "whatsapp" in channels
                and patient.phone
                and allowed(patient, prefs, "whatsapp", care_without_consent=care_without_consent)
                and await adapter.normalize_recipient(db, clinic_id, patient.phone)
            ),
        )
    return Preview(channels=channels, contacts=contacts)


async def prepare(db: AsyncSession, clinic_id: UUID, user_id: UUID, data: ReminderRequest):
    available_channels, _ = await available(db, clinic_id)
    clinic_settings = await NotificationService.get_clinic_settings(db, clinic_id)
    care_without_consent = bool(clinic_settings and clinic_settings.care_without_consent)
    if data.channels:
        channels = [name for name in data.channels if name in available_channels]
    else:
        # Keep the scheduler's full order and fallback policy, including
        # other registered transports. Never offer disabled mail as a fallback.
        channels = await NotificationGateway._clinic_channels(db, clinic_id)
        if "email" not in available_channels:
            channels = [name for name in channels if name != "email"]
    result = ReminderResult(prepared=[], skipped=dict.fromkeys(data.appointment_ids, "unavailable"))
    messages = []
    clinic = await db.get(Clinic, clinic_id)
    for visit, patient, prefs in await visits(db, clinic_id, data.appointment_ids, lock=True):
        addressed = [
            c for c in channels if c == "push" or (patient.email if c == "email" else patient.phone)
        ]
        if not addressed or not (patient.email or patient.phone):
            result.skipped[visit.id] = "channel"
            continue
        msg = await enqueue_reminder(db, visit, clinic, patient, channels=channels, user_id=user_id)
        if msg is None:
            result.skipped[visit.id] = "duplicate"
        elif msg.status == "skipped":
            result.skipped[visit.id] = (
                "channel"
                if any(
                    allowed(patient, prefs, c, care_without_consent=care_without_consent)
                    for c in addressed
                )
                else "consent"
            )
        else:
            del result.skipped[visit.id]
            result.prepared.append(visit.id)
            messages.append(msg.id)
    return result, messages


async def deliver(clinic_id: UUID, ids: list[UUID]):
    """Kick only this batch after commit. The normal worker can recover queued rows."""
    async with async_session_maker() as db:
        for message_id in ids:
            msg = await db.scalar(
                select(CommunicationMessage).where(
                    CommunicationMessage.clinic_id == clinic_id,
                    CommunicationMessage.id == message_id,
                    CommunicationMessage.status == "queued",
                )
            )
            if msg is not None:
                await NotificationGateway._dispatch_one(db, msg)
