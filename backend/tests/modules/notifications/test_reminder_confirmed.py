"""A confirmed appointment gets the automatic reminder too (#1281).

The sweep picked only ``scheduled`` appointments, so a visit staff had
confirmed (for example after calling the patient) got no reminder and no
check-in link, though the link accepts ``scheduled`` and ``confirmed``
alike (ADR 0037).
"""

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth.models import Clinic, ClinicMembership, User
from app.modules.agenda.models import Appointment
from app.modules.agenda.service import AppointmentService
from app.modules.notifications import tasks
from app.modules.notifications.models import (
    ClinicNotificationSettings,
    CommunicationMessage,
    NotificationTemplate,
)
from app.modules.patients.models import Patient


async def _clinic_with_reminders(db: AsyncSession) -> tuple[Clinic, User]:
    clinic = Clinic(id=uuid4(), name="Rem", tax_id=f"B{uuid4().hex[:8]}", address={}, settings={})
    dentist = User(
        email=f"d-{uuid4().hex[:8]}@test.clinic", password_hash="x", first_name="D", last_name="E"
    )
    db.add_all([clinic, dentist])
    await db.flush()
    db.add_all(
        [
            ClinicMembership(user_id=dentist.id, clinic_id=clinic.id, role="dentist"),
            NotificationTemplate(
                clinic_id=clinic.id,
                channel="email",
                template_key="appointment_reminder",
                locale="es",
                subject="Recordatorio",
                body_html="<p>{{patient_name}}</p>",
                is_system=False,
            ),
            ClinicNotificationSettings(
                clinic_id=clinic.id,
                settings={
                    "appointment_reminder": {"enabled": True, "auto_send": True, "hours_before": 24}
                },
            ),
        ]
    )
    await db.flush()
    return clinic, dentist


async def _visit_in_3h(db: AsyncSession, clinic: Clinic, dentist: User, name: str) -> Appointment:
    patient = Patient(
        id=uuid4(), clinic_id=clinic.id, first_name=name, last_name="Q", email=f"{name}@example.com"
    )
    db.add(patient)
    await db.flush()
    start = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=3)
    return await AppointmentService.create_appointment(
        db,
        clinic.id,
        {
            "patient_id": patient.id,
            "professional_id": dentist.id,
            "start_time": start,
            "end_time": start + timedelta(minutes=30),
        },
    )


async def _sweep(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    @asynccontextmanager
    async def session():
        yield db

    monkeypatch.setattr(settings, "ALLOWED_ORIGINS", "https://clinic.example")
    monkeypatch.setattr(tasks, "async_session_maker", session)
    await tasks.process_appointment_reminders()


async def _reminders(db: AsyncSession, clinic_id: UUID) -> list[CommunicationMessage]:
    rows = await db.scalars(
        select(CommunicationMessage).where(
            CommunicationMessage.clinic_id == clinic_id,
            CommunicationMessage.template_key == "appointment_reminder",
        )
    )
    return list(rows.all())


async def test_confirmed_appointment_gets_the_reminder(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    clinic, dentist = await _clinic_with_reminders(db_session)
    scheduled = await _visit_in_3h(db_session, clinic, dentist, "sched")
    confirmed = await _visit_in_3h(db_session, clinic, dentist, "conf")
    cancelled = await _visit_in_3h(db_session, clinic, dentist, "canc")
    # Committed first: the cancellation's event handlers use their own session.
    await db_session.commit()
    await AppointmentService.transition(db_session, confirmed, "confirmed")
    await AppointmentService.transition(db_session, cancelled, "cancelled")
    await db_session.commit()
    clinic_id, expected = clinic.id, {scheduled.patient_id, confirmed.patient_id}

    await _sweep(db_session, monkeypatch)

    reminders = await _reminders(db_session, clinic_id)
    assert len(reminders) == 2
    assert {msg.patient_id for msg in reminders} == expected
    assert all(msg.context_data["checkin_url"] for msg in reminders)


async def test_confirming_after_the_reminder_does_not_remind_twice(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    clinic, dentist = await _clinic_with_reminders(db_session)
    visit = await _visit_in_3h(db_session, clinic, dentist, "once")
    await db_session.commit()
    clinic_id = clinic.id

    await _sweep(db_session, monkeypatch)
    assert len(await _reminders(db_session, clinic_id)) == 1

    await AppointmentService.transition(db_session, visit, "confirmed")
    await db_session.commit()
    await _sweep(db_session, monkeypatch)
    assert len(await _reminders(db_session, clinic_id)) == 1
