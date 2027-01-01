"""``PATCH /treatment-plans/{id}/status`` only completes or archives a plan.

Confirm, reopen, close and reactivate have their own endpoints, and the
patient's acceptance activates a plan.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User
from app.modules.odontogram.models import Treatment
from app.modules.patients.models import Patient
from app.modules.treatment_plan.models import PlannedTreatmentItem, TreatmentPlan

pytestmark = pytest.mark.asyncio
BASE = "/api/v1/treatment_plan/treatment-plans"


async def _plan(db: AsyncSession, patient: Patient, status: str, *item_statuses: str):
    user_id = await db.scalar(select(User.id).limit(1))
    plan = TreatmentPlan(
        clinic_id=patient.clinic_id,
        patient_id=patient.id,
        created_by=user_id,
        plan_number=str(uuid4()),
        status=status,
        closure_reason="expired" if status == "closed" else None,
        closed_at=datetime.now(UTC) if status == "closed" else None,
    )
    db.add(plan)
    for item_status in item_statuses:
        treatment = Treatment(
            clinic_id=patient.clinic_id,
            patient_id=patient.id,
            clinical_type="crown",
            status="planned",
            recorded_at=datetime.now(UTC),
        )
        db.add(
            PlannedTreatmentItem(
                clinic_id=patient.clinic_id,
                treatment_plan=plan,
                treatment=treatment,
                status=item_status,
            )
        )
    await db.commit()
    return plan


async def _patch(client: AsyncClient, headers: dict, plan_id, status: str):
    return await client.patch(f"{BASE}/{plan_id}/status", headers=headers, json={"status": status})


@pytest.mark.parametrize(
    ("current", "target", "hint"),
    [
        ("draft", "pending", "confirm"),
        ("pending", "draft", "reopen"),
        ("pending", "active", "accepts"),
        ("draft", "closed", "close"),
        ("pending", "closed", "close"),
        ("active", "closed", "close"),
        ("closed", "draft", "reactivate"),
    ],
)
async def test_workflow_transitions_stay_with_their_endpoint(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
    current: str,
    target: str,
    hint: str,
) -> None:
    plan = await _plan(db_session, test_patient, current, "pending")

    response = await _patch(client, auth_headers, plan.id, target)

    assert response.status_code == 400, response.text
    assert hint in response.json()["message"]
    await db_session.refresh(plan)
    assert plan.status == current


async def test_every_allowed_transition_is_dedicated_or_handled() -> None:
    from app.modules.treatment_plan.service import (
        DEDICATED_PLAN_TRANSITIONS,
        VALID_PLAN_TRANSITIONS,
    )

    allowed = {(old, new) for old, targets in VALID_PLAN_TRANSITIONS.items() for new in targets}
    assert allowed - set(DEDICATED_PLAN_TRANSITIONS) == {
        ("active", "completed"),
        ("completed", "archived"),
    }
    assert set(DEDICATED_PLAN_TRANSITIONS) <= allowed


async def test_complete_needs_every_item_finished(
    client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient: Patient,
) -> None:
    open_plan = await _plan(db_session, test_patient, "active", "completed", "pending")
    done_plan = await _plan(db_session, test_patient, "active", "completed", "cancelled")

    refused = await _patch(client, auth_headers, open_plan.id, "completed")
    assert refused.status_code == 400, refused.text

    done = await _patch(client, auth_headers, done_plan.id, "completed")
    assert done.status_code == 200, done.text
    archived = await _patch(client, auth_headers, done_plan.id, "archived")
    assert archived.status_code == 200, archived.text
    assert archived.json()["data"]["status"] == "archived"
