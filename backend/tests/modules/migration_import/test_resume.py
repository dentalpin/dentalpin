"""Resuming an import, and releasing one a restart interrupted (#1784)."""

import asyncio
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.auth.models import User
from app.modules.billing.models import Invoice
from app.modules.budget.models import Budget, BudgetItem
from app.modules.catalog.models import TreatmentCatalogItem, TreatmentCategory
from app.modules.migration_import.models import EntityMapping, ImportJob, ImportWarning
from app.modules.migration_import.service import ImportJobService, _job_lock_key, _job_session
from app.modules.migration_import.tasks import fail_interrupted_imports
from app.modules.odontogram.models import Treatment
from app.modules.payments.models import Payment
from tests.modules.migration_import.test_payment_refund_order import _build_dpmf
from tests.modules.migration_import.test_pending_item_sessions import _run, _set_raw

pytestmark = pytest.mark.asyncio


async def test_second_run_still_resolves_the_client_of_mapped_links(
    db_session, test_clinic, tmp_path
):
    client = str(uuid4())
    patients = [str(uuid4()), str(uuid4())]
    first_run = {
        "patient": [
            (p, f"p{i}", {"given_name": f"P{i}", "family_name": "Lopez"})
            for i, p in enumerate(patients)
        ],
        "patient_client_link": [
            (str(uuid4()), f"l{i}", {"patient_uuid": p, "client_uuid": client})
            for i, p in enumerate(patients)
        ],
    }
    _build_dpmf(tmp_path / "first.dpm", first_run)
    await _run(db_session, test_clinic.id, tmp_path / "first.dpm")

    # The same links plus the rows an interrupted run had not reached.
    _build_dpmf(
        tmp_path / "second.dpm",
        {
            **first_run,
            "payment": [
                (
                    str(uuid4()),
                    "pay",
                    {
                        "client_uuid": client,
                        "amount": "100.00",
                        "payment_kind": 1,
                        "paid_on": "2024-03-01",
                    },
                )
            ],
            "fiscal_document": [
                (
                    str(uuid4()),
                    "inv",
                    {
                        "client_uuid": client,
                        "document_number": "F-1",
                        "issue_date": "2024-03-01",
                        "total_amount": "100.00",
                    },
                )
            ],
        },
    )
    await _run(db_session, test_clinic.id, tmp_path / "second.dpm")

    failed = await db_session.scalars(
        select(ImportWarning.message).where(ImportWarning.code == "mapper.failed")
    )
    assert failed.all() == []
    invoices = await db_session.scalars(
        select(Invoice.id).where(Invoice.clinic_id == test_clinic.id)
    )
    assert len(invoices.all()) == 1
    # A family payment is split between the patients of the client.
    shares = (
        await db_session.execute(
            select(Payment.patient_id, Payment.amount).where(Payment.clinic_id == test_clinic.id)
        )
    ).all()
    assert len({patient_id for patient_id, _ in shares}) == 2
    assert sum(amount for _, amount in shares) == Decimal("100.00")


async def test_second_run_finishes_what_the_interrupted_one_left(
    db_session, test_clinic, tmp_path, monkeypatch
):
    """The first run dies before the post-pipeline passes, with the performed
    treatment imported and its planned twin not reached yet."""
    patient, budget, line = str(uuid4()), str(uuid4()), str(uuid4())
    catalog, performed, planned = str(uuid4()), str(uuid4()), str(uuid4())
    treatment = {
        "patient_uuid": patient,
        "budget_line_uuid": line,
        "teeth": [16],
        "start_date": date.today().isoformat(),
        "notes": "crown",
    }
    entities = {
        "patient": [(patient, "p", {"given_name": "Ana", "family_name": "Lopez"})],
        "budget": [(budget, "b", {"patient_uuid": patient, "quote_date": "2024-06-01"})],
        "budget_line": [
            (
                line,
                "bl",
                {
                    "budget_uuid": budget,
                    "treatment_uuid": catalog,
                    "applied_treatment_uuid": performed,
                    "unit_amount": "80.00",
                },
            )
        ],
        "applied_treatment": [(performed, "done", {**treatment, "status_code": 5})],
    }
    _build_dpmf(tmp_path / "patient.dpm", {"patient": entities["patient"]})
    await _run(db_session, test_clinic.id, tmp_path / "patient.dpm")
    category = TreatmentCategory(id=uuid4(), clinic_id=test_clinic.id, key="resume")
    item = TreatmentCatalogItem(
        id=uuid4(),
        clinic_id=test_clinic.id,
        category_id=category.id,
        internal_code="CROWN",
        default_price=Decimal("80.00"),
    )
    db_session.add(category)
    await db_session.flush()
    db_session.add(item)
    await db_session.flush()
    db_session.add(
        EntityMapping(
            clinic_id=test_clinic.id,
            job_id=await db_session.scalar(select(ImportJob.id)),
            source_system="gesden",
            entity_type="treatment_catalog_item",
            source_canonical_uuid=catalog,
            dentalpin_table="treatment_catalog_items",
            dentalpin_id=item.id,
        )
    )
    await db_session.commit()

    _build_dpmf(tmp_path / "first.dpm", entities)
    _set_raw(tmp_path / "first.dpm", "applied_treatment", performed, {"IdTipoOdg": 26})
    with monkeypatch.context() as patched:

        async def die(*args, **kwargs):
            raise RuntimeError("restart")

        patched.setattr(ImportJobService, "_finalise_migrated_budgets", staticmethod(die))
        with pytest.raises(RuntimeError, match="restart"):
            await _run(db_session, test_clinic.id, tmp_path / "first.dpm")
    await db_session.commit()
    job = await db_session.scalar(
        select(ImportJob).where(ImportJob.original_filename == "first.dpm")
    )
    job.status = "failed"
    await db_session.commit()

    entities["applied_treatment"].append((planned, "plan", {**treatment, "status_code": 3}))
    _build_dpmf(tmp_path / "second.dpm", entities)
    for row in (performed, planned):
        _set_raw(tmp_path / "second.dpm", "applied_treatment", row, {"IdTipoOdg": 26})
    await _run(db_session, test_clinic.id, tmp_path / "second.dpm")

    db_session.expire_all()
    status, total = (await db_session.execute(select(Budget.status, Budget.total))).one()
    assert (status, total) == ("accepted", Decimal("80.00"))
    treatment_id = await db_session.scalar(select(Treatment.id).where(Treatment.notes == "crown"))
    assert await db_session.scalar(select(BudgetItem.treatment_id)) == treatment_id
    mapped = await db_session.scalars(
        select(EntityMapping.dentalpin_id).where(
            EntityMapping.entity_type == "applied_treatment_record",
            EntityMapping.source_canonical_uuid.in_((performed, planned)),
        )
    )
    assert mapped.all() == [treatment_id, treatment_id]


async def _executing_job(db_session, clinic_id, path):
    admin_id = await db_session.scalar(select(User.id).where(User.email == "test@example.com"))
    job = ImportJob(
        clinic_id=clinic_id,
        created_by=admin_id,
        status="executing",
        original_filename=path.name,
        file_path=str(path),
        file_size=0,
    )
    db_session.add(job)
    await db_session.commit()
    return job


async def test_only_a_job_without_a_live_task_is_marked_failed(db_session, test_clinic, tmp_path):
    job = await _executing_job(db_session, test_clinic.id, tmp_path / "x.dpm")

    async with _job_session(job.id) as running:
        assert running is not None
        await fail_interrupted_imports()
        await db_session.refresh(job)
        assert job.status == "executing"
        async with _job_session(job.id) as second:
            assert second is None

    await fail_interrupted_imports()
    await db_session.refresh(job)
    assert job.status == "failed"
    assert "interrupted" in job.error


async def test_an_import_cancelled_during_the_unlock_releases_the_lock(db_session, monkeypatch):
    job_id = uuid4()
    execute = AsyncConnection.execute

    async def cancelled(self, statement, *args, **kwargs):
        if "pg_advisory_unlock" in str(statement):
            raise asyncio.CancelledError
        return await execute(self, statement, *args, **kwargs)

    with monkeypatch.context() as patched:
        patched.setattr(AsyncConnection, "execute", cancelled)
        with pytest.raises(asyncio.CancelledError):
            async with _job_session(job_id):
                pass

    # Not the app's pool: it could hand back the connection that has the lock.
    for _ in range(50):
        if await db_session.scalar(select(func.pg_try_advisory_xact_lock(_job_lock_key(job_id)))):
            return
        await asyncio.sleep(0.1)
    pytest.fail("the lock is still held")


async def test_a_running_import_is_not_marked_failed(
    db_session, test_clinic, tmp_path, monkeypatch
):
    path = tmp_path / "live.dpm"
    _build_dpmf(path, {"patient": [(str(uuid4()), "p", {"given_name": "A", "family_name": "B"})]})
    job = await _executing_job(db_session, test_clinic.id, path)
    job.status = "validated"
    interrupted = await _executing_job(db_session, test_clinic.id, tmp_path / "earlier.dpm")
    seen = []

    async def pipeline(db, running_job, *, passphrase):
        seen.append(running_job.status)
        seen.append(await ImportJobService.fail_interrupted_jobs())

    monkeypatch.setattr(ImportJobService, "_run_pipeline", staticmethod(pipeline))
    await ImportJobService.execute_in_background(
        job.id, test_clinic.id, passphrase=None, import_fiscal_compliance=False
    )
    await db_session.refresh(job)
    await db_session.refresh(interrupted)
    # The dead one was released before this run started, this one never.
    assert (seen, job.status) == (["executing", 0], "completed")
    assert interrupted.status == "failed"
