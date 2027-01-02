"""A history of imported recalls must not make appointment linking ambiguous (#1451)."""

from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.modules.migration_import.models import EntityMapping, ImportJob
from app.modules.recalls.models import Recall
from tests.modules.migration_import.test_payment_refund_order import _build_dpmf
from tests.modules.migration_import.test_pending_item_sessions import _run
from tests.modules.recalls.test_auto_link_on_schedule import _schedule
from tests.modules.recalls.test_auto_link_on_schedule import dentist_id as dentist_id

pytestmark = pytest.mark.asyncio


def _row(patient, year, **extra):
    return (
        str(uuid4()),
        str(year),
        {
            "patient_uuid": patient,
            "scheduled_date": f"{year}-06-01",
            "comments": str(year),
            **extra,
        },
    )


async def _recalls(db, clinic_id):
    rows = await db.scalars(
        select(Recall)
        .where(Recall.clinic_id == clinic_id)
        .execution_options(populate_existing=True)
    )
    return {row.reason_note: row for row in rows}


async def test_booking_links_and_completes_only_latest_open_recall(
    db_session, test_clinic, tmp_path, client, auth_headers, dentist_id, monkeypatch
):
    # Exercise both sides of a commit boundary, including an empty final batch.
    monkeypatch.setattr("app.modules.migration_import.service._COMMIT_BATCH", 2)
    patient = str(uuid4())
    path = tmp_path / "history.dpm"
    _build_dpmf(
        path,
        {
            "patient": [(patient, "1", {"given_name": "Ana", "family_name": "Lopez"})],
            "recall": [
                _row(patient, 2021),
                _row(patient, 2019),
                _row(patient, 2020, contact_date="2020-05-02"),
                _row(patient, 2022, attended=True),
            ],
        },
    )
    await _run(db_session, test_clinic.id, path)
    rows = await _recalls(db_session, test_clinic.id)
    latest = rows["2021"]
    response = await _schedule(client, auth_headers, str(latest.patient_id), dentist_id)
    assert response.status_code == 201, response.text
    appointment_id = response.json()["data"]["id"]
    await db_session.refresh(latest)
    assert str(latest.linked_appointment_id) == appointment_id
    assert latest.status == "contacted_scheduled"
    for status in ("checked_in", "in_treatment", "completed"):
        response = await client.post(
            f"/api/v1/agenda/appointments/{appointment_id}/transitions",
            headers=auth_headers,
            json={"to_status": status},
        )
        assert response.status_code == 200, response.text

    # Importing the same file again must not reopen the completed recall.
    await _run(db_session, test_clinic.id, path)
    rows = await _recalls(db_session, test_clinic.id)
    assert {note: r.status for note, r in rows.items()} == {
        "2019": "cancelled",
        "2020": "cancelled",
        "2021": "done",
        "2022": "done",
    }
    assert rows["2020"].contact_attempt_count == 1
    assert rows["2019"].completed_at is None
    mappings = await db_session.scalars(
        select(EntityMapping.dentalpin_id).where(
            EntityMapping.clinic_id == test_clinic.id, EntityMapping.entity_type == "recall"
        )
    )
    assert sorted(mappings) == sorted(r.id for r in rows.values())


async def test_dated_recall_wins_over_undated_and_ties_are_stable(
    db_session, test_clinic, tmp_path
):
    patient = str(uuid4())
    path = tmp_path / "ties.dpm"
    first, second = sorted([str(uuid4()), str(uuid4())])
    common = {"patient_uuid": patient, "scheduled_date": "2021-06-01"}
    _build_dpmf(
        path,
        {
            "patient": [(patient, "1", {"given_name": "Ana", "family_name": "Lopez"})],
            "recall": [
                (second, "2", {**common, "comments": "second"}),
                (first, "1", {**common, "comments": "first"}),
                _row(patient, 2023, scheduled_date=None),
            ],
        },
    )
    await _run(db_session, test_clinic.id, path)
    rows = await _recalls(db_session, test_clinic.id)
    assert {note: r.status for note, r in rows.items()} == {
        "first": "pending",
        "second": "cancelled",
        "2023": "cancelled",
    }


async def test_preserve_existing_clinic_recall_and_keep_patients_separate(
    db_session, test_clinic, tmp_path
):
    ana, ben = str(uuid4()), str(uuid4())
    path = tmp_path / "patients.dpm"
    _build_dpmf(
        path,
        {
            "patient": [
                (ana, "1", {"given_name": "Ana", "family_name": "Lopez"}),
                (ben, "2", {"given_name": "Ben", "family_name": "Smith"}),
            ]
        },
    )
    await _run(db_session, test_clinic.id, path)
    ana_id = await db_session.scalar(
        select(EntityMapping.dentalpin_id).where(
            EntityMapping.clinic_id == test_clinic.id,
            EntityMapping.entity_type == "patient",
            EntityMapping.source_canonical_uuid == ana,
        )
    )
    db_session.add(
        Recall(
            clinic_id=test_clinic.id,
            patient_id=ana_id,
            reason="other",
            reason_note="clinic",
            due_month=date(2020, 1, 1),
            status="pending",
        )
    )
    await db_session.commit()
    path = tmp_path / "recalls.dpm"
    _build_dpmf(
        path, {"recall": [_row(ana, 2023), _row(ben, 2021, scheduled=True), _row(ben, 2019)]}
    )
    await _run(db_session, test_clinic.id, path)
    rows = await _recalls(db_session, test_clinic.id)
    assert {note: r.status for note, r in rows.items()} == {
        "clinic": "pending",
        "2023": "cancelled",
        "2021": "contacted_scheduled",
        "2019": "cancelled",
    }


async def test_reupload_after_interruption_includes_already_committed_recalls(
    db_session, test_clinic, tmp_path, monkeypatch
):
    patient = str(uuid4())
    path = tmp_path / "interrupted.dpm"
    _build_dpmf(
        path,
        {
            "patient": [(patient, "1", {"given_name": "Ana", "family_name": "Lopez"})],
            "recall": [_row(patient, 2019), _row(patient, 2020), _row(patient, 2021)],
        },
    )

    async def interrupt(ctx, source_uuids):
        raise RuntimeError("interrupted after the last batch")

    with monkeypatch.context() as patch:
        patch.setattr("app.modules.migration_import.service._COMMIT_BATCH", 1)
        patch.setattr("app.modules.migration_import.service.finalise_recall_history", interrupt)
        with pytest.raises(RuntimeError, match="interrupted after the last batch"):
            await _run(db_session, test_clinic.id, path)
    await db_session.rollback()
    await db_session.refresh(test_clinic)
    job = (
        await db_session.scalars(select(ImportJob).where(ImportJob.clinic_id == test_clinic.id))
    ).one()
    job.status = "failed"
    await db_session.commit()
    # A different file must not finalise this failed job's history.
    other = tmp_path / "other.dpm"
    other_patient = str(uuid4())
    _build_dpmf(
        other,
        {
            "patient": [(other_patient, "2", {"given_name": "Ben", "family_name": "Smith"})],
            "recall": [_row(other_patient, 2024)],
        },
    )
    await _run(db_session, test_clinic.id, other)
    assert [r.status for r in (await _recalls(db_session, test_clinic.id)).values()] == [
        "pending"
    ] * 4
    await _run(db_session, test_clinic.id, path)
    rows = await _recalls(db_session, test_clinic.id)
    assert {note: r.status for note, r in rows.items()} == {
        "2019": "cancelled",
        "2020": "cancelled",
        "2021": "pending",
        "2024": "pending",
    }
