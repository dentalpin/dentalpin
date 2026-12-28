"""Clinic-local recall timing, eligibility and gateway deduplication (#1958)."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.modules.agenda.models import Appointment
from app.modules.notifications.models import CommunicationMessage, NotificationPreference
from app.modules.notifications.service import NotificationService
from app.modules.patients.models import Patient
from app.modules.recall_reminders.handlers import _on_recall_created
from app.modules.recall_reminders.tasks import send_recall_reminders
from app.modules.recalls.models import Recall
from app.modules.recalls.service import RecallService

pytestmark = pytest.mark.asyncio
# 09:00 on May 18 in Kiritimati, still May 17 in UTC.
NOW = datetime(2026, 5, 17, 19, tzinfo=UTC)
TODAY = date(2026, 5, 18)
JUNE = date(2026, 6, 1)


async def _configure(db: AsyncSession, clinic: Clinic, **options) -> None:
    clinic.timezone = "Pacific/Kiritimati"
    await NotificationService.update_clinic_settings(
        db, clinic.id, {"settings": {"recall_reminder": {"recall_mode": "before_due", **options}}}
    )


async def _recall(db: AsyncSession, patient: Patient, **changes) -> Recall:
    values = {
        "clinic_id": patient.clinic_id,
        "patient_id": patient.id,
        "due_month": JUNE,
        "reason": "ortho_review",
        "reason_note": "Private",
        "created_at": NOW - timedelta(days=90),
        "updated_at": changes.get("created_at", NOW - timedelta(days=90)),
        **changes,
    }
    recall = Recall(**values)
    db.add(recall)
    await db.commit()
    return recall


async def _created(db: AsyncSession, recall: Recall) -> None:
    await _on_recall_created(
        {
            "clinic_id": str(recall.clinic_id),
            "patient_id": str(recall.patient_id),
            "recall_id": str(recall.id),
            "due_month": recall.due_month.isoformat(),
            "reason": recall.reason,
        },
        db=db,
    )
    await db.commit()


async def _messages(db: AsyncSession, clinic: Clinic) -> list[CommunicationMessage]:
    return list(
        await db.scalars(
            select(CommunicationMessage)
            .where(CommunicationMessage.clinic_id == clinic.id)
            .execution_options(populate_existing=True)
        )
    )


@pytest.mark.parametrize("explicit", [False, True])
async def test_creation_mode_and_sweep(db_session, test_clinic, test_patient, explicit):
    if explicit:
        await _configure(db_session, test_clinic, recall_mode="created", days_before=14)
    recall = await _recall(db_session, test_patient)
    await _created(db_session, recall)
    await send_recall_reminders(NOW)
    [msg] = await _messages(db_session, test_clinic)
    assert msg.dedup_key == f"recall_reminder:{recall.id}"
    assert msg.triggered_by_event == "recall.created"


async def test_exact_day_takes_priority_over_month_bucket(db_session, test_clinic, test_patient):
    await _configure(db_session, test_clinic)
    await _recall(db_session, test_patient, due_month=date(2026, 5, 1), due_date=JUNE)
    await send_recall_reminders(NOW)
    [msg] = await _messages(db_session, test_clinic)
    assert msg.status == "queued"


@pytest.mark.parametrize("exact", [False, True])
async def test_local_day_and_dedup(db_session, test_clinic, test_patient, exact):
    await _configure(db_session, test_clinic)
    recall = await _recall(
        db_session, test_patient, due_date=JUNE + timedelta(days=1) if exact else None
    )
    await _created(db_session, recall)
    send_at = NOW + timedelta(days=int(exact))
    await send_recall_reminders(send_at - timedelta(days=1))
    await send_recall_reminders(send_at - timedelta(hours=1))
    assert await _messages(db_session, test_clinic) == []
    await asyncio.gather(send_recall_reminders(send_at), send_recall_reminders(send_at))
    await send_recall_reminders(send_at + timedelta(days=1))
    [msg] = await _messages(db_session, test_clinic)
    assert msg.status == "queued"
    assert msg.dedup_key == f"recall_reminder_due:{recall.id}:2026-06-01"
    assert msg.triggered_by_event is None
    assert msg.context_data["due_month"] == "junio de 2026"
    assert msg.context_data.get("reason") == ""
    assert "Private" not in str(msg.context_data)


@pytest.mark.parametrize(
    "status",
    [
        "pending",
        "contacted_no_answer",
        "done",
        "cancelled",
        "contacted_declined",
        "contacted_scheduled",
        "needs_review",
    ],
)
async def test_status(db_session, test_clinic, test_patient, status):
    await _configure(db_session, test_clinic)
    await _recall(db_session, test_patient, status=status)
    await send_recall_reminders(NOW)
    assert bool(await _messages(db_session, test_clinic)) == (
        status in ("pending", "contacted_no_answer")
    )


async def test_linked_even_if_pending(db_session, test_clinic, test_patient):
    await _configure(db_session, test_clinic)
    professional = await db_session.scalar(
        select(ClinicMembership.user_id).where(ClinicMembership.clinic_id == test_clinic.id)
    )
    visit = Appointment(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        professional_id=professional,
        start_time=NOW,
        end_time=NOW + timedelta(hours=1),
    )
    db_session.add(visit)
    await db_session.flush()
    await _recall(db_session, test_patient, linked_appointment_id=visit.id)
    await send_recall_reminders(NOW)
    assert await _messages(db_session, test_clinic) == []


@pytest.mark.parametrize("field", ["enabled", "auto_send"])
async def test_disabled(db_session, test_clinic, test_patient, field):
    await _configure(db_session, test_clinic, **{field: False})
    recall = await _recall(db_session, test_patient)
    await _created(db_session, recall)
    await send_recall_reminders(NOW)
    assert await _messages(db_session, test_clinic) == []


@pytest.mark.parametrize("field, value", [("status", "archived"), ("do_not_contact", True)])
async def test_excluded_patient(db_session, test_clinic, test_patient, field, value):
    await _configure(db_session, test_clinic)
    setattr(test_patient, field, value)
    await _recall(db_session, test_patient)
    await send_recall_reminders(NOW)
    assert await _messages(db_session, test_clinic) == []


async def test_opt_out_and_later_permission(db_session, test_clinic, test_patient):
    prefs = NotificationPreference(
        clinic_id=test_clinic.id, patient_id=test_patient.id, preferences={"recall_reminder": False}
    )
    db_session.add(prefs)
    recall = await _recall(db_session, test_patient)
    await _created(db_session, recall)
    await _configure(db_session, test_clinic)
    await send_recall_reminders(NOW)
    skipped = await _messages(db_session, test_clinic)
    assert len(skipped) == 2
    assert {msg.status for msg in skipped} == {"skipped"}
    assert {msg.error_message for msg in skipped} == {"patient_opted_out_of_recall_reminder"}
    prefs.preferences = {"recall_reminder": True}
    await db_session.commit()
    await send_recall_reminders(NOW + timedelta(days=1))
    assert [m.status for m in await _messages(db_session, test_clinic)].count("queued") == 1


@pytest.mark.parametrize(
    "month, exact, created, expected",
    [
        (date(2026, 5, 1), None, NOW, True),
        (date(2026, 5, 1), None, NOW - timedelta(days=7, hours=9), True),
        (date(2026, 5, 1), None, NOW - timedelta(days=7, hours=9, seconds=1), False),
        (date(2026, 5, 1), TODAY + timedelta(days=7), NOW - timedelta(days=90), True),
        (date(2026, 5, 1), TODAY + timedelta(days=6), NOW - timedelta(days=90), False),
        (date(2026, 5, 1), TODAY, NOW, True),
        (date(2026, 5, 1), TODAY - timedelta(days=1), NOW, False),
        (date(2026, 4, 1), None, NOW, False),
    ],
)
async def test_effective_day(
    db_session, test_clinic, test_patient, month, exact, created, expected
):
    await _configure(db_session, test_clinic)
    await _recall(db_session, test_patient, due_month=month, due_date=exact, created_at=created)
    await send_recall_reminders(NOW)
    assert bool(await _messages(db_session, test_clinic)) == expected


async def test_snooze(db_session, test_clinic, test_patient):
    await _configure(db_session, test_clinic)
    recall = await _recall(db_session, test_patient)
    await send_recall_reminders(NOW)
    await RecallService.snooze(db_session, test_clinic.id, recall.id, 1, None, None)
    await db_session.commit()
    await send_recall_reminders(NOW + timedelta(days=29))
    assert len(await _messages(db_session, test_clinic)) == 1
    await send_recall_reminders(NOW + timedelta(days=30))
    await send_recall_reminders(NOW + timedelta(days=31))
    assert {m.dedup_key for m in await _messages(db_session, test_clinic)} == {
        f"recall_reminder_due:{recall.id}:2026-06-01",
        f"recall_reminder_due:{recall.id}:2026-07-01",
    }


async def test_snooze_reopens_past_window(db_session, test_clinic, test_patient):
    await _configure(db_session, test_clinic)
    recall = await _recall(db_session, test_patient, due_month=date(2026, 4, 1))
    await RecallService.snooze(db_session, test_clinic.id, recall.id, 1, None, None)
    recall.updated_at = NOW
    await db_session.commit()
    await send_recall_reminders(NOW)
    assert len(await _messages(db_session, test_clinic)) == 1


@pytest.mark.parametrize("age, sent, expected", [(30, None, 1), (31, None, 2), (45, 2, 1)])
async def test_recent_creation(db_session, test_clinic, test_patient, age, sent, expected):
    recall = await _recall(db_session, test_patient)
    await _created(db_session, recall)
    [msg] = await _messages(db_session, test_clinic)
    msg.created_at = NOW - timedelta(days=age)
    if sent:
        msg.sent_at = NOW - timedelta(days=sent)
        msg.status = "sent"
    await _configure(db_session, test_clinic)
    await send_recall_reminders(NOW)
    assert len(await _messages(db_session, test_clinic)) == expected


async def test_clinic_isolation(db_session, test_clinic, test_patient):
    await _configure(db_session, test_clinic, days_before=1)
    other = Clinic(id=uuid4(), name="Other", tax_id="B99999999", timezone="UTC")
    db_session.add(other)
    await db_session.flush()
    other_patient = Patient(
        clinic_id=other.id, first_name="A", last_name="B", email="a@example.test"
    )
    db_session.add(other_patient)
    await db_session.flush()
    await _configure(db_session, other, days_before=14)
    other.timezone = "UTC"
    await _recall(db_session, other_patient)
    await _recall(db_session, test_patient, clinic_id=other.id)
    await _recall(
        db_session, test_patient, due_month=TODAY.replace(day=1), due_date=TODAY + timedelta(days=1)
    )
    await send_recall_reminders(NOW)
    assert await _messages(db_session, other) == []
    [msg] = await _messages(db_session, test_clinic)
    assert msg.patient_id == test_patient.id
    await send_recall_reminders(NOW + timedelta(hours=14))
    [msg] = await _messages(db_session, other)
    assert msg.patient_id == other_patient.id


async def test_recent_edit_reopens_once_but_not_for_future_or_overdue(
    db_session, test_clinic, test_patient
):
    await _configure(db_session, test_clinic)
    recall = await _recall(
        db_session,
        test_patient,
        due_month=TODAY.replace(day=1),
        due_date=JUNE,
        updated_at=NOW - timedelta(days=90),
    )
    recall.due_date = TODAY + timedelta(days=5)
    recall.updated_at = NOW
    await db_session.commit()
    await send_recall_reminders(NOW)
    assert len(await _messages(db_session, test_clinic)) == 1
    recall.updated_at = NOW + timedelta(hours=1)
    await db_session.commit()
    await send_recall_reminders(NOW + timedelta(days=1))
    assert len(await _messages(db_session, test_clinic)) == 1
    distant = await _recall(db_session, test_patient, due_month=date(2026, 8, 1), updated_at=NOW)
    expired = await _recall(
        db_session,
        test_patient,
        due_month=TODAY.replace(day=1),
        due_date=TODAY - timedelta(days=1),
        updated_at=NOW,
    )
    await send_recall_reminders(NOW)
    messages = await _messages(db_session, test_clinic)
    assert all(str(item.id) not in msg.dedup_key for item in (distant, expired) for msg in messages)


async def test_scheduled_reason_renders_empty(db_session, test_clinic, test_patient):
    from jinja2 import Template

    await _configure(db_session, test_clinic)
    await _recall(db_session, test_patient)
    await send_recall_reminders(NOW)
    [msg] = await _messages(db_session, test_clinic)
    assert Template("Reason: {{ reason }}").render(**msg.context_data) == "Reason: "
