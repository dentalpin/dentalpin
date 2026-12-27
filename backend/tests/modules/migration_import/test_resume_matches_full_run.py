"""An import stopped after any commit and run again ends like one that never
stopped (#1784).

Every row is its own batch here, so "after any commit" covers a stop between
two rows, between two entity types and inside the post-pipeline passes.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select, update

from app.core.auth.models import Clinic, ClinicMembership, User
from app.modules.budget.models import Budget, BudgetItem
from app.modules.catalog.models import TreatmentCatalogItem, TreatmentCategory
from app.modules.migration_import import service as import_service
from app.modules.migration_import.models import EntityMapping, ImportJob
from app.modules.migration_import.service import ImportJobService
from app.modules.odontogram.models import ToothRecord, Treatment
from app.modules.payments.models import PatientEarnedEntry
from app.modules.treatment_plan.models import (
    PlannedTreatmentItem,
    PlannedTreatmentItemSession,
    TreatmentPlan,
)
from tests.modules.migration_import.test_payment_refund_order import _build_dpmf
from tests.modules.migration_import.test_pending_item_sessions import _set_raw

pytestmark = pytest.mark.asyncio

_CROWN, _EXTRACTION = {"IdTipoOdg": 26}, {"IdTipoOdg": 35}


def _uuid(n: int) -> str:
    """Rows are read in canonical UUID order, so the number sets the order."""
    return f"{n:08d}-0000-4000-8000-000000000000"


_PATIENT, _DOCTOR, _CATALOG = _uuid(1), _uuid(2), _uuid(3)
_DRAFT, _ACCEPTED = _uuid(10), _uuid(11)
_DRAFT_LINE, _ACCEPTED_LINE = _uuid(20), _uuid(21)
# The extraction comes first in the file but is the later one in time.
_TWIN_BEFORE, _EXTRACTED, _CROWNED, _TWIN_AFTER, _PENDING, _SAME_LINE, _SAME_LINE_2 = (
    _uuid(n) for n in range(30, 37)
)


def _write_file(path) -> None:
    def treatment(notes, start, **extra):
        return {
            "patient_uuid": _PATIENT,
            "professional_uuid": _DOCTOR,
            "teeth": [16],
            "start_date": start,
            "notes": notes,
            "amount": "80.00",
            **extra,
        }

    def line(budget, applied):
        return {
            "budget_uuid": budget,
            "treatment_uuid": _CATALOG,
            "applied_treatment_uuid": applied,
            "unit_amount": "80.00",
        }

    quote = {"patient_uuid": _PATIENT, "quote_date": "2024-01-15"}
    first, second = {"budget_line_uuid": _DRAFT_LINE}, {"IdTto": 7}
    treatments = {
        _TWIN_BEFORE: (treatment("twin 1", "2024-05-01", status_code=3, **first), _EXTRACTION),
        _EXTRACTED: (treatment("extraction", "2024-06-01", status_code=5, **first), _EXTRACTION),
        _CROWNED: (treatment("crown", "2024-02-01", status_code=5), {**_CROWN, **second}),
        _TWIN_AFTER: (treatment("twin 2", "2024-01-20", status_code=3), {**_CROWN, **second}),
        # Two more that name a quote line, while the line names another treatment.
        _SAME_LINE: (treatment("other", "2024-07-01", status_code=5, **first, teeth=[26]), _CROWN),
        _SAME_LINE_2: (
            treatment(
                "other 2",
                "2024-08-01",
                status_code=5,
                teeth=[36],
                budget_line_uuid=_ACCEPTED_LINE,
            ),
            _CROWN,
        ),
        _PENDING: (treatment("pending", date.today().isoformat(), status_code=3), _CROWN),
    }
    _build_dpmf(
        path,
        {
            "professional": [
                (_DOCTOR, "doc", {"given_name": "Eva", "family_name": "Ruiz", "role": "other"})
            ],
            "patient": [(_PATIENT, "p", {"given_name": "Ana", "family_name": "Lopez"})],
            "budget": [
                (_DRAFT, "draft", quote),
                (_ACCEPTED, "accepted", {**quote, "accepted_date": "2024-01-20"}),
            ],
            "budget_line": [
                (_DRAFT_LINE, "l1", line(_DRAFT, _EXTRACTED)),
                (_ACCEPTED_LINE, "l2", line(_ACCEPTED, _CROWNED)),
            ],
            "applied_treatment": [
                (row, f"t{i}", payload) for i, (row, (payload, _)) in enumerate(treatments.items())
            ],
            "applied_treatment_phase": [
                (
                    _uuid(40 + n),
                    f"ph{n}",
                    {
                        "applied_treatment_uuid": _PENDING,
                        "phase_number": n,
                        "percent_to_bill": 50,
                        "status_code": 1,
                    },
                )
                for n in (1, 2)
            ],
            "debt": [
                (
                    _uuid(50),
                    "d",
                    {
                        "patient_uuid": _PATIENT,
                        "applied_treatment_uuid": _TWIN_AFTER,
                        "owed_amount": "80.00",
                        "due_date": "2024-02-01",
                    },
                )
            ],
        },
    )
    for row, (_, raw) in treatments.items():
        _set_raw(path, "applied_treatment", row, raw)


async def _clinic(db_session, admin_id):
    """A clinic whose catalog already has the treatment of the quote lines."""
    clinic = Clinic(id=uuid4(), name="Resume", tax_id="B12345678", address={}, settings={})
    db_session.add(clinic)
    await db_session.flush()
    category = TreatmentCategory(id=uuid4(), clinic_id=clinic.id, key="resume")
    db_session.add(category)
    await db_session.flush()
    item = TreatmentCatalogItem(
        id=uuid4(),
        clinic_id=clinic.id,
        category_id=category.id,
        internal_code="CROWN",
        default_price=Decimal("80.00"),
    )
    job = ImportJob(
        clinic_id=clinic.id,
        created_by=admin_id,
        status="completed",
        original_filename="catalog",
        file_path="catalog",
        file_size=0,
    )
    db_session.add_all([item, job])
    await db_session.flush()
    db_session.add(
        EntityMapping(
            clinic_id=clinic.id,
            job_id=job.id,
            source_system="gesden",
            entity_type="treatment_catalog_item",
            source_canonical_uuid=_CATALOG,
            dentalpin_table="treatment_catalog_items",
            dentalpin_id=item.id,
        )
    )
    await db_session.commit()
    return clinic.id


async def _import(db_session, clinic_id, admin_id, path, *, stop_after=None) -> bool:
    """Run the pipeline; ``True`` when it was stopped after that many commits."""
    job = ImportJob(
        clinic_id=clinic_id,
        created_by=admin_id,
        status="executing",
        original_filename=path.name,
        file_path=str(path),
        file_size=0,
        started_at=datetime.now(UTC),
    )
    db_session.add(job)
    await db_session.commit()
    job_id = job.id
    commit, commits = db_session.commit, 0

    async def counting_commit():
        nonlocal commits
        await commit()
        commits += 1
        if commits == stop_after:
            raise RuntimeError("restart")

    stopped = False
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(db_session, "commit", counting_commit)
        try:
            await ImportJobService._run_pipeline(db_session, job, passphrase=None)
        except RuntimeError as exc:
            assert str(exc) == "restart"
            stopped = True
    await db_session.rollback()
    db_session.expire_all()
    job = await db_session.get(ImportJob, job_id)
    job.status = "failed" if stopped else "completed"
    job.completed_at = None if stopped else datetime.now(UTC)
    await db_session.commit()
    return stopped


async def _snapshot(db_session, clinic_id) -> dict[str, list]:
    async def rows(*columns, join=(), where):
        query = select(*columns).select_from(where.left.table)
        for target, on in join:
            query = query.outerjoin(target, on)
        return sorted(map(tuple, (await db_session.execute(query.where(where))).all()), key=repr)

    return {
        "quotes": await rows(
            Budget.budget_number,
            Budget.status,
            Budget.accepted_via,
            Budget.total,
            where=Budget.clinic_id == clinic_id,
        ),
        "quote lines": await rows(
            Budget.budget_number,
            Treatment.notes,
            join=[
                (Budget, Budget.id == BudgetItem.budget_id),
                (Treatment, Treatment.id == BudgetItem.treatment_id),
            ],
            where=BudgetItem.clinic_id == clinic_id,
        ),
        "treatments": await rows(
            Treatment.notes,
            Treatment.status,
            Budget.budget_number,
            join=[
                (BudgetItem, BudgetItem.id == Treatment.budget_item_id),
                (Budget, Budget.id == BudgetItem.budget_id),
            ],
            where=Treatment.clinic_id == clinic_id,
        ),
        "plan items": await rows(
            TreatmentPlan.title,
            PlannedTreatmentItem.sequence_order,
            PlannedTreatmentItem.notes,
            PlannedTreatmentItemSession.sequence,
            PlannedTreatmentItemSession.amount,
            join=[
                (TreatmentPlan, TreatmentPlan.id == PlannedTreatmentItem.treatment_plan_id),
                (
                    PlannedTreatmentItemSession,
                    PlannedTreatmentItemSession.plan_item_id == PlannedTreatmentItem.id,
                ),
            ],
            where=PlannedTreatmentItem.clinic_id == clinic_id,
        ),
        "teeth": await rows(
            ToothRecord.tooth_number,
            ToothRecord.general_condition,
            where=ToothRecord.clinic_id == clinic_id,
        ),
        "earned": await rows(
            PatientEarnedEntry.amount,
            Treatment.notes,
            join=[(Treatment, Treatment.id == PatientEarnedEntry.treatment_id)],
            where=PatientEarnedEntry.clinic_id == clinic_id,
        ),
        "staff": await rows(
            User.first_name,
            ClinicMembership.role,
            join=[(User, User.id == ClinicMembership.user_id)],
            where=ClinicMembership.clinic_id == clinic_id,
        ),
        "mappings": await rows(
            EntityMapping.entity_type,
            EntityMapping.source_canonical_uuid,
            EntityMapping.dentalpin_table,
            where=EntityMapping.clinic_id == clinic_id,
        ),
    }


async def test_a_run_stopped_after_any_commit_ends_like_a_full_one(
    db_session, test_clinic, tmp_path, monkeypatch
):
    monkeypatch.setattr(import_service, "_COMMIT_BATCH", 1)
    admin_id = await db_session.scalar(select(User.id).where(User.email == "test@example.com"))
    path = tmp_path / "clinic.dpm"
    _write_file(path)

    clinic_id = await _clinic(db_session, admin_id)
    await _import(db_session, clinic_id, admin_id, path)
    full = await _snapshot(db_session, clinic_id)
    assert [quote[1:] for quote in full["quotes"]] == [("accepted", "manual", Decimal("80.00"))] * 2
    assert {treatment for _, treatment in full["quote lines"]} == {"extraction", "crown"}
    assert full["teeth"] == [(16, "missing"), (26, "crown"), (36, "crown")]
    assert full["staff"] == [("Eva", "dentist")]

    differences = {}
    stop_after = 1
    while True:
        clinic_id = await _clinic(db_session, admin_id)
        if not await _import(db_session, clinic_id, admin_id, path, stop_after=stop_after):
            break
        await _import(db_session, clinic_id, admin_id, path)
        resumed = await _snapshot(db_session, clinic_id)
        for part, rows in full.items():
            if resumed[part] != rows:
                differences[(stop_after, part)] = resumed[part]
        stop_after += 1

    assert stop_after > 15
    assert differences == {}


async def test_a_finished_import_does_not_undo_a_later_role_change(
    db_session, test_clinic, tmp_path, monkeypatch
):
    monkeypatch.setattr(import_service, "_COMMIT_BATCH", 1)
    admin_id = await db_session.scalar(select(User.id).where(User.email == "test@example.com"))
    path = tmp_path / "clinic.dpm"
    _write_file(path)
    clinic_id = await _clinic(db_session, admin_id)
    role = select(ClinicMembership.role).where(ClinicMembership.clinic_id == clinic_id)
    assert await _import(db_session, clinic_id, admin_id, path, stop_after=12)
    await _import(db_session, clinic_id, admin_id, path)
    assert await db_session.scalar(role) == "dentist"

    await db_session.execute(
        update(ClinicMembership)
        .where(ClinicMembership.clinic_id == clinic_id)
        .values(role="assistant", is_professional=False)
    )
    await db_session.commit()
    await _import(db_session, clinic_id, admin_id, path)
    assert await db_session.scalar(role) == "assistant"
