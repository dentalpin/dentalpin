"""Importing a DPMF suppresses patient messages, not appointment events."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.events import event_bus
from app.modules.agenda.models import Appointment
from app.modules.migration_import.dpmf import open_dpmf
from app.modules.migration_import.models import ImportJob, ImportWarning
from app.modules.migration_import.service import ImportJobService
from app.modules.notifications.handlers import NotificationHandlers
from app.modules.notifications.models import CommunicationMessage
from tests.modules.migration_import.test_appointment_notes_routing import _bootstrap, _ctx
from tests.modules.migration_import.test_dpmf_reader import _build_minimal_dpmf


@pytest.mark.asyncio
async def test_imported_patient_and_future_appointment_do_not_enqueue(
    db_session, monkeypatch, tmp_path
):
    clinic, admin, professional, _ = await _bootstrap(db_session)
    ctx = await _ctx(db_session, clinic.id, admin.id)
    professional_uuid = str(uuid4())
    await ctx.resolver.set(
        entity_type="professional",
        canonical_uuid=professional_uuid,
        source_system="gesden",
        dentalpin_table="users",
        dentalpin_id=professional.id,
    )
    package = tmp_path / "test.dpm"
    _build_minimal_dpmf(package)
    with sqlite3.connect(package) as conn:
        conn.execute(
            "UPDATE patient SET payload = ? WHERE canonical_uuid = ?",
            (
                json.dumps(
                    {"given_name": "Test", "family_name": "Patient", "email": "patient@example.org"}
                ),
                "uuid-1",
            ),
        )
        conn.execute("CREATE TABLE appointment AS SELECT * FROM patient WHERE 0")
        conn.execute("INSERT INTO _entities VALUES (?, ?, ?)", ("appointment", 1, "0.1.0"))
        payload = {
            "patient_uuid": "uuid-1",
            "professional_uuid": professional_uuid,
            "scheduled_date": (datetime.now(UTC) + timedelta(days=30)).date().isoformat(),
            "scheduled_time": "10:00:00",
            "duration_minutes": 30,
            "coarse_status": "scheduled",
        }
        conn.execute(
            "INSERT INTO appointment VALUES (?, ?, ?, ?, ?, ?)",
            (str(uuid4()), "a1", "gesden", json.dumps(payload), "{}", "2026-01-01T00:00:00Z"),
        )
    with open_dpmf(package) as handle:
        digest = handle.recompute_integrity_hash()
    with sqlite3.connect(package) as conn:
        conn.execute("UPDATE _meta SET value = ? WHERE key = 'integrity_hash'", (digest,))

    job = await db_session.get(ImportJob, ctx.job_id)
    job.file_path = str(package)
    events = []

    async def observe_appointment(data):
        events.append(data)

    monkeypatch.setattr(
        event_bus,
        "_handlers",
        {
            "patient.created": [NotificationHandlers.on_patient_created],
            "appointment.scheduled": [
                NotificationHandlers.on_appointment_scheduled,
                observe_appointment,
            ],
        },
    )
    await ImportJobService._run_pipeline(db_session, job, passphrase=None)
    warnings = (
        (await db_session.execute(select(ImportWarning).where(ImportWarning.job_id == job.id)))
        .scalars()
        .all()
    )
    assert not [warning for warning in warnings if warning.severity == "error"]
    appointments = (
        (await db_session.execute(select(Appointment).where(Appointment.clinic_id == clinic.id)))
        .scalars()
        .all()
    )
    assert len(appointments) == 1
    messages = (
        (
            await db_session.execute(
                select(CommunicationMessage).where(
                    CommunicationMessage.clinic_id == clinic.id,
                    CommunicationMessage.template_key.in_(["welcome", "appointment_confirmation"]),
                )
            )
        )
        .scalars()
        .all()
    )
    assert messages == []
    assert len(events) == 1
    assert events[0]["appointment_id"] == str(appointments[0].id)
