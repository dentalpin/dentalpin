"""prescription.issued / prescription.cancelled name the acting user (#1750).

The activity journal and the patient timeline take the actor from the
event payload; without a ``user_id`` both rows were stored with no staff
member.
"""

from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.activity_journal.models import ActivityJournalEntry
from app.modules.patient_timeline.models import PatientTimeline
from app.modules.patients.models import Patient


@pytest.mark.asyncio
async def test_issue_and_cancel_are_attributed_to_the_user(
    client, auth_headers, test_clinic: Clinic, test_patient: Patient, db_session: AsyncSession
):
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = UUID(me.json()["data"]["user"]["id"])
    pid = str(test_patient.id)
    created = await client.post(
        f"/api/v1/prescriptions/patients/{pid}/prescriptions",
        json={"patient_id": pid, "items": [{"medication_name": "Ibuprofeno"}]},
        headers=auth_headers,
    )
    assert created.status_code == 201, created.text
    rx_id = created.json()["data"]["id"]
    for action in ("issue", "cancel"):
        response = await client.post(
            f"/api/v1/prescriptions/prescriptions/{rx_id}/{action}", headers=auth_headers
        )
        assert response.status_code == 200, response.text

    journal = {
        row.event_type: row
        for row in (
            await db_session.execute(
                select(ActivityJournalEntry).where(
                    ActivityJournalEntry.clinic_id == test_clinic.id,
                    ActivityJournalEntry.event_type.like("prescription.%"),
                )
            )
        ).scalars()
    }
    assert set(journal) == {"prescription.issued", "prescription.cancelled"}
    for event_type, row in journal.items():
        assert row.actor_id == user_id, event_type
        assert str(row.source_entity_id) == rx_id, event_type

    timeline = {
        row.event_type: row
        for row in (
            await db_session.execute(
                select(PatientTimeline).where(
                    PatientTimeline.clinic_id == test_clinic.id,
                    PatientTimeline.event_type.like("prescription.%"),
                )
            )
        ).scalars()
    }
    assert set(timeline) == {"prescription.issued", "prescription.cancelled"}
    for event_type, row in timeline.items():
        assert row.created_by == user_id, event_type
