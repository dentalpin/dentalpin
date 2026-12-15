"""Imported pending treatments can be completed from the plan (#1654).

``AppliedTreatmentMapper`` writes ``PlannedTreatmentItem`` rows directly,
so an item only got sessions from ``applied_treatment_phase`` rows. Most
source treatments have none, and every completion goes through a session:
``complete_item`` answered "No pending sessions to complete" (400) on an
active migrated plan. Phases that did land were worth 0.00, so completing
one booked nothing. This test runs the whole ``_run_pipeline`` on a real
DPMF file.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.auth.models import User
from app.modules.migration_import.models import ImportJob
from app.modules.migration_import.service import ImportJobService
from app.modules.odontogram.models import Treatment
from app.modules.treatment_plan.models import PlannedTreatmentItem, TreatmentPlan
from app.modules.treatment_plan.service import TreatmentPlanService
from tests.modules.migration_import.test_payment_refund_order import _build_dpmf

_CROWN = {"IdTipoOdg": 26}


def _set_raw(path: Path, entity_type: str, canonical_uuid: str, raw: dict) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            f'UPDATE "{entity_type}" SET raw_source_data = ? WHERE canonical_uuid = ?',
            (json.dumps(raw), canonical_uuid),
        )
        conn.commit()
    finally:
        conn.close()


async def _run(db_session, clinic_id, path: Path):
    admin_id = (
        await db_session.execute(select(User.id).where(User.email == "test@example.com"))
    ).scalar_one()
    job = ImportJob(
        clinic_id=clinic_id,
        created_by=admin_id,
        status="executing",
        original_filename=path.name,
        file_path=str(path),
        file_size=path.stat().st_size,
    )
    db_session.add(job)
    await db_session.commit()
    await ImportJobService._run_pipeline(db_session, job, passphrase=None)
    return admin_id


async def _item_for(db_session, clinic_id, notes: str) -> PlannedTreatmentItem:
    return (
        await db_session.execute(
            select(PlannedTreatmentItem)
            .join(Treatment, Treatment.id == PlannedTreatmentItem.treatment_id)
            .where(PlannedTreatmentItem.clinic_id == clinic_id, Treatment.notes == notes)
            .options(selectinload(PlannedTreatmentItem.sessions))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


@pytest.mark.asyncio
async def test_imported_pending_items_are_completable(
    db_session, test_clinic, tmp_path: Path
) -> None:
    patient_uuid = str(uuid4())
    plain_uuid = str(uuid4())
    phased_uuid = str(uuid4())
    recent = (date.today() - timedelta(days=30)).isoformat()
    path = tmp_path / "pending.dpm"
    _build_dpmf(
        path,
        {
            "patient": [(patient_uuid, "10", {"given_name": "Ana", "family_name": "Lopez"})],
            "applied_treatment": [
                (
                    plain_uuid,
                    "t1",
                    {
                        "patient_uuid": patient_uuid,
                        "status_code": 3,
                        "start_date": recent,
                        "teeth": [16],
                        "amount": "450.00",
                        "notes": "corona 16",
                    },
                ),
                (
                    phased_uuid,
                    "t2",
                    {
                        "patient_uuid": patient_uuid,
                        "status_code": 3,
                        "start_date": recent,
                        "teeth": [26],
                        "amount": "500.00",
                        "notes": "corona 26",
                    },
                ),
            ],
            "applied_treatment_phase": [
                (
                    str(uuid4()),
                    "p1",
                    {
                        "applied_treatment_uuid": phased_uuid,
                        "phase_number": 1,
                        "percent_to_bill": 40,
                        "status_code": 1,
                    },
                ),
            ],
        },
    )
    _set_raw(path, "applied_treatment", plain_uuid, _CROWN)
    _set_raw(path, "applied_treatment", phased_uuid, _CROWN)

    admin_id = await _run(db_session, test_clinic.id, path)

    # No phases: one session worth the imported price, like add_item.
    plain = await _item_for(db_session, test_clinic.id, "corona 16")
    assert [(s.status, s.amount) for s in plain.sessions] == [("pending", Decimal("450.00"))]

    # A phase: exactly that session (no extra default one), worth its share.
    phased = await _item_for(db_session, test_clinic.id, "corona 26")
    assert [(s.status, s.amount) for s in phased.sessions] == [("pending", Decimal("200.00"))]

    plan = await db_session.get(TreatmentPlan, plain.treatment_plan_id)
    assert plan.status == "active"
    done = await TreatmentPlanService.complete_item(
        db_session, test_clinic.id, plan.id, plain.id, admin_id
    )
    assert done is not None and done.status == "completed"


@pytest.mark.asyncio
async def test_finalise_is_idempotent(db_session, test_clinic, tmp_path: Path) -> None:
    patient_uuid = str(uuid4())
    treatment_uuid = str(uuid4())
    path = tmp_path / "rerun.dpm"
    _build_dpmf(
        path,
        {
            "patient": [(patient_uuid, "10", {"given_name": "Ana", "family_name": "Lopez"})],
            "applied_treatment": [
                (
                    treatment_uuid,
                    "t1",
                    {
                        "patient_uuid": patient_uuid,
                        "status_code": 3,
                        "start_date": (date.today() - timedelta(days=5)).isoformat(),
                        "teeth": [11],
                        "amount": "80.00",
                        "notes": "corona 11",
                    },
                )
            ],
        },
    )
    _set_raw(path, "applied_treatment", treatment_uuid, _CROWN)
    await _run(db_session, test_clinic.id, path)
    await _run(db_session, test_clinic.id, path)

    item = await _item_for(db_session, test_clinic.id, "corona 11")
    assert [s.amount for s in item.sessions] == [Decimal("80.00")]
