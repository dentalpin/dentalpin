"""A clinic without a notification settings row still gets reminders (#1911).

The ``clinic_notification_settings`` row is created lazily, on the first
``GET /api/v1/notifications/settings``. The sweep only walked clinics that had
one, so a clinic whose staff never opened a screen loading those settings sent
confirmations (a missing row reads as the defaults there) but no reminders.
"""

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth.models import Clinic, ClinicMembership, User
from app.modules.agenda.service import AppointmentService
from app.modules.notifications import tasks
from app.modules.notifications.models import ClinicNotificationSettings, CommunicationMessage
from app.modules.patients.models import Patient


async def _clinic_with_visit_in_3h(db: AsyncSession, row: ClinicNotificationSettings | None):
    clinic = Clinic(id=uuid4(), name="Rem", tax_id=f"B{uuid4().hex[:8]}", address={}, settings={})
    dentist = User(
        email=f"d-{uuid4().hex[:8]}@test.clinic", password_hash="x", first_name="D", last_name="E"
    )
    db.add_all([clinic, dentist])
    await db.flush()
    db.add(ClinicMembership(user_id=dentist.id, clinic_id=clinic.id, role="dentist"))
    if row is not None:
        row.clinic_id = clinic.id
        db.add(row)
    patient = Patient(
        id=uuid4(),
        clinic_id=clinic.id,
        first_name="P",
        last_name="Q",
        email=f"{uuid4().hex[:8]}@example.com",
    )
    db.add(patient)
    await db.flush()
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=3)
    await AppointmentService.create_appointment(
        db,
        clinic.id,
        {
            "patient_id": patient.id,
            "professional_id": dentist.id,
            "start_time": start,
            "end_time": start + timedelta(minutes=30),
        },
    )
    return clinic.id


async def _sweep(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    @asynccontextmanager
    async def session():
        yield db

    monkeypatch.setattr(settings, "ALLOWED_ORIGINS", "https://clinic.example")
    monkeypatch.setattr(tasks, "async_session_maker", session)
    await tasks.process_appointment_reminders()


async def _reminder_count(db: AsyncSession, clinic_id: UUID) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(CommunicationMessage)
        .where(
            CommunicationMessage.clinic_id == clinic_id,
            CommunicationMessage.template_key == "appointment_reminder",
        )
    )


async def test_clinic_without_settings_row_is_reminded_with_defaults(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    no_row = await _clinic_with_visit_in_3h(db_session, None)
    defaults = await _clinic_with_visit_in_3h(db_session, ClinicNotificationSettings())
    disabled = await _clinic_with_visit_in_3h(
        db_session,
        ClinicNotificationSettings(
            settings={"appointment_reminder": {"enabled": False, "auto_send": True}}
        ),
    )
    await db_session.commit()

    await _sweep(db_session, monkeypatch)

    assert await _reminder_count(db_session, defaults) == 1
    assert await _reminder_count(db_session, no_row) == 1
    assert await _reminder_count(db_session, disabled) == 0
    # The sweep reads a missing row as the defaults; it does not create one.
    assert (
        await db_session.scalar(
            select(func.count())
            .select_from(ClinicNotificationSettings)
            .where(ClinicNotificationSettings.clinic_id == no_row)
        )
        == 0
    )
