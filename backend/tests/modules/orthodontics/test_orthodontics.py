"""Orthodontics slices a+b: cases, controls, plan link, installments, recalls."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.service import hash_password
from app.core.events import EventType
from app.modules.orthodontics.models import OrthoControl
from app.modules.orthodontics.schemas import (
    OrthoCaseCreate,
    OrthoControlCreate,
    OrthoControlUpdate,
)
from app.modules.orthodontics.service import (
    OrthoCaseService,
    OrthoControlService,
    OrthoSettingsService,
)
from app.modules.patient_timeline.models import PatientTimeline


async def _professional(db_session, clinic_id, role="dentist"):
    user = User(
        id=uuid4(),
        email=f"ortho-{uuid4().hex[:6]}@t.c",
        password_hash=hash_password("TestPass1234"),
        first_name="Orto",
        last_name="Doncista",
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    db_session.add(ClinicMembership(id=uuid4(), user_id=user.id, clinic_id=clinic_id, role=role))
    await db_session.commit()
    return user


def _case_data(patient_id):
    return OrthoCaseCreate(
        patient_id=patient_id,
        appliance_type="brackets_metal",
        start_date=date(2026, 1, 15),
        estimated_months=18,
    )


@pytest.mark.asyncio
async def test_case_control_lifecycle(db_session: AsyncSession, test_clinic: Clinic, test_patient):
    doc = await _professional(db_session, test_clinic.id)
    case, ann = await OrthoCaseService.create(
        db_session, test_clinic.id, _case_data(test_patient.id)
    )
    await db_session.commit()
    assert case.status == "active"
    assert ann["control_count"] == 0

    control = await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(
            upper_wire="NiTi .014",
            lower_wire="NiTi .012",
            procedures=["power_chain"],
            hygiene="good",
            next_control_weeks=4,
        ),
        performed_by=doc.id,
    )
    await db_session.commit()
    assert control.procedures == ["power_chain"]
    await db_session.refresh(case)
    assert case.current_upper_wire == "NiTi .014"
    assert case.current_lower_wire == "NiTi .012"

    # Null wires leave the in-mouth state untouched.
    await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(procedures=["ligature_change"], next_control_weeks=4),
        performed_by=doc.id,
    )
    await db_session.commit()
    await db_session.refresh(case)
    assert case.current_upper_wire == "NiTi .014"

    found = await OrthoCaseService.get(db_session, test_clinic.id, case.id)
    assert found is not None
    assert found[1]["control_count"] == 2
    assert found[1]["next_due"] is not None

    closed, _ = await OrthoCaseService.change_status(
        db_session, test_clinic.id, case.id, "finished", None
    )
    await db_session.commit()
    assert closed is not None and closed.finished_at is not None

    with pytest.raises(ValueError, match="finished"):
        await OrthoControlService.register(
            db_session,
            test_clinic.id,
            case.id,
            OrthoControlCreate(procedures=[]),
            performed_by=doc.id,
        )


@pytest.mark.asyncio
async def test_non_professional_rejected(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    recep = await _professional(db_session, test_clinic.id, role="receptionist")
    with pytest.raises(ValueError, match="Invalid professional"):
        await OrthoCaseService.create(
            db_session,
            test_clinic.id,
            OrthoCaseCreate(
                patient_id=test_patient.id,
                appliance_type="aligners",
                professional_id=recep.id,
            ),
        )


@pytest.mark.asyncio
async def test_tenancy_isolation(db_session: AsyncSession, test_clinic: Clinic, test_patient):
    other_clinic = Clinic(
        id=uuid4(),
        name="Other Clinic",
        tax_id="B99999991",
        address={"street": "Calle Otra", "city": "Madrid"},
        settings={"slot_duration_min": 15},
    )
    db_session.add(other_clinic)
    await db_session.commit()

    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await db_session.commit()
    assert await OrthoCaseService.get(db_session, other_clinic.id, case.id) is None
    assert (
        await OrthoCaseService.list_for_patient(db_session, other_clinic.id, test_patient.id) == []
    )


@pytest.mark.asyncio
async def test_settings_seed_idempotent(db_session: AsyncSession, test_clinic: Clinic):
    first = await OrthoSettingsService.get_or_seed(db_session, test_clinic.id)
    await db_session.commit()
    assert len(first.wires) >= 10
    assert "power_chain" in first.procedures
    second = await OrthoSettingsService.get_or_seed(db_session, test_clinic.id)
    await db_session.commit()
    assert first.id == second.id


async def _plan_with_item(db_session, clinic_id, patient_id, professional_id):
    """Build the plan + item through TreatmentPlanService so the item
    carries the real default session (single pending session worth the
    treatment's price snapshot) instead of zero sessions."""
    from app.modules.odontogram.models import Treatment
    from app.modules.treatment_plan.service import TreatmentPlanService

    treatment = Treatment(
        clinic_id=clinic_id,
        patient_id=patient_id,
        clinical_type="orthodontics",
        scope="global_mouth",
        status="planned",
        recorded_at=datetime.now(UTC),
        price_snapshot=Decimal("1200.00"),
    )
    db_session.add(treatment)
    await db_session.flush()
    plan = await TreatmentPlanService.create(
        db_session,
        clinic_id,
        professional_id,
        {"patient_id": patient_id, "title": "Ortho plan"},
    )
    item = await TreatmentPlanService.add_item(
        db_session, clinic_id, plan.id, {"treatment_id": treatment.id}
    )
    await db_session.commit()
    # expire_on_commit=False in this suite: add_item loaded plan.items as
    # empty before the item existed, and the stale collection would shadow
    # the committed row for every later reader in this session. Refresh
    # only that collection (a global expire_all poisons every ORM object
    # the test touches later -> MissingGreenlet on attribute access).
    await db_session.refresh(plan, ["items"])
    return plan, item


async def _recall_count(db_session, clinic_id, patient_id):
    from app.modules.recalls.models import Recall

    result = await db_session.execute(
        select(func.count(Recall.id)).where(
            Recall.clinic_id == clinic_id,
            Recall.patient_id == patient_id,
            Recall.reason == "ortho_review",
        )
    )
    return result.scalar_one()


@pytest.mark.asyncio
async def test_plan_link_schedule_installments(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    doc = await _professional(db_session, test_clinic.id)
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await db_session.commit()

    plan, item = await _plan_with_item(db_session, test_clinic.id, test_patient.id, doc.id)
    linked, _ = await OrthoCaseService.link_plan(
        db_session, test_clinic.id, case.id, plan.id, item.id
    )
    await db_session.commit()
    assert linked is not None
    assert linked.treatment_plan_id == plan.id
    assert linked.plan_item_id == item.id

    schedule = await OrthoCaseService.generate_schedule(
        db_session, test_clinic.id, case.id, 200.0, 2, 500.0
    )
    await db_session.commit()
    # The item's default session (1200 pending) is REPLACED, not kept
    # alongside the new ones: down 200 + 2 x 500 == 1200 pending.
    assert len(schedule["sessions"]) == 3
    assert schedule["sessions"][0]["label"] == "Down payment"
    assert schedule["sessions"][1]["label"] == "Installment 1"
    assert schedule["pending_count"] == 3
    assert schedule["completed_count"] == 0

    reread = await OrthoCaseService.installments(db_session, test_clinic.id, case.id)
    assert len(reread["sessions"]) == 3


@pytest.mark.asyncio
async def test_generate_schedule_rejects_sum_mismatch(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    doc = await _professional(db_session, test_clinic.id)
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await db_session.commit()
    plan, item = await _plan_with_item(db_session, test_clinic.id, test_patient.id, doc.id)
    await OrthoCaseService.link_plan(db_session, test_clinic.id, case.id, plan.id, item.id)
    await db_session.commit()
    # 200 + 2 x 100 = 400 against 1200 pending.
    with pytest.raises(ValueError, match="does not match"):
        await OrthoCaseService.generate_schedule(
            db_session, test_clinic.id, case.id, 200.0, 2, 100.0
        )


@pytest.mark.asyncio
async def test_generate_schedule_refuses_completed_sessions(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    from app.modules.treatment_plan.models import PlannedTreatmentItemSession

    doc = await _professional(db_session, test_clinic.id)
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await db_session.commit()
    plan, item = await _plan_with_item(db_session, test_clinic.id, test_patient.id, doc.id)
    await OrthoCaseService.link_plan(db_session, test_clinic.id, case.id, plan.id, item.id)
    await db_session.commit()
    session = (
        (
            await db_session.execute(
                select(PlannedTreatmentItemSession).where(
                    PlannedTreatmentItemSession.plan_item_id == item.id
                )
            )
        )
        .scalars()
        .first()
    )
    session.status = "completed"
    await db_session.commit()
    with pytest.raises(ValueError, match="completed"):
        await OrthoCaseService.generate_schedule(
            db_session, test_clinic.id, case.id, 200.0, 2, 500.0
        )

    unlinked, _ = await OrthoCaseService.unlink_plan(db_session, test_clinic.id, case.id)
    await db_session.commit()
    assert unlinked is not None and unlinked.treatment_plan_id is None

    with pytest.raises(ValueError, match="No treatment plan linked"):
        await OrthoCaseService.installments(db_session, test_clinic.id, case.id)


@pytest.mark.asyncio
async def test_plan_link_second_case_conflicts(
    client, auth_headers, db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    doc = await _professional(db_session, test_clinic.id)
    plan, item = await _plan_with_item(db_session, test_clinic.id, test_patient.id, doc.id)
    first, _ = await OrthoCaseService.create(
        db_session, test_clinic.id, _case_data(test_patient.id)
    )
    second, _ = await OrthoCaseService.create(
        db_session, test_clinic.id, _case_data(test_patient.id)
    )
    await db_session.commit()
    ok = await client.post(
        f"/api/v1/orthodontics/cases/{first.id}/plan-link",
        json={"treatment_plan_id": str(plan.id), "plan_item_id": str(item.id)},
        headers=auth_headers,
    )
    assert ok.status_code == 200, ok.text
    clash = await client.post(
        f"/api/v1/orthodontics/cases/{second.id}/plan-link",
        json={"treatment_plan_id": str(plan.id), "plan_item_id": str(item.id)},
        headers=auth_headers,
    )
    assert clash.status_code == 409


@pytest.mark.asyncio
async def test_plan_link_rejects_foreign_plan(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await db_session.commit()
    with pytest.raises(ValueError, match="Invalid treatment plan"):
        await OrthoCaseService.link_plan(db_session, test_clinic.id, case.id, uuid4(), uuid4())


@pytest.mark.asyncio
async def test_control_creates_recall_unless_paused(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    doc = await _professional(db_session, test_clinic.id)
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await db_session.commit()

    await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(procedures=["power_chain"], next_control_weeks=4),
        performed_by=doc.id,
    )
    await db_session.commit()
    assert await _recall_count(db_session, test_clinic.id, test_patient.id) == 1

    # Duplicate-guard: a second control updates the same pending row.
    await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(procedures=["ipr"], next_control_weeks=6),
        performed_by=doc.id,
    )
    await db_session.commit()
    assert await _recall_count(db_session, test_clinic.id, test_patient.id) == 1

    await OrthoCaseService.change_status(db_session, test_clinic.id, case.id, "paused", None)
    await db_session.commit()
    await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(procedures=["ipr"], next_control_weeks=4),
        performed_by=doc.id,
    )
    await db_session.commit()
    assert await _recall_count(db_session, test_clinic.id, test_patient.id) == 1


@pytest.mark.asyncio
async def test_control_for_archived_patient_records_without_recall(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    """Recalls refuses an archived patient (#1526): the control is still
    recorded, just without a next-control recall."""
    from app.modules.patients.service import PatientService

    doc = await _professional(db_session, test_clinic.id)
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await db_session.commit()
    await PatientService.archive_patient(db_session, test_patient)
    await db_session.commit()

    control = await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(procedures=["power_chain"], next_control_weeks=4),
        performed_by=doc.id,
    )
    await db_session.commit()
    assert control.id is not None
    assert await _recall_count(db_session, test_clinic.id, test_patient.id) == 0


@pytest.mark.asyncio
async def test_transferred_out_suggests_plan_close(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    doc = await _professional(db_session, test_clinic.id)
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await db_session.commit()
    plan, item = await _plan_with_item(db_session, test_clinic.id, test_patient.id, doc.id)
    await OrthoCaseService.link_plan(db_session, test_clinic.id, case.id, plan.id, item.id)
    await db_session.commit()

    moved, annotation = await OrthoCaseService.change_status(
        db_session, test_clinic.id, case.id, "transferred_out", "moved away"
    )
    await db_session.commit()
    assert moved is not None and moved.status == "transferred_out"
    assert annotation["plan_close_suggested"] is True


@pytest.mark.asyncio
async def test_control_appointment_link_validated(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    from app.modules.agenda.models import Appointment

    doc = await _professional(db_session, test_clinic.id)
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await db_session.commit()
    start = datetime.now(UTC) + timedelta(days=1)
    appointment = Appointment(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        professional_id=doc.id,
        start_time=start,
        end_time=start + timedelta(minutes=30),
        status="scheduled",
    )
    db_session.add(appointment)
    await db_session.commit()

    control = await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(procedures=[], appointment_id=appointment.id),
        performed_by=doc.id,
    )
    await db_session.commit()
    assert control.appointment_id == appointment.id

    with pytest.raises(ValueError, match="Invalid appointment"):
        await OrthoControlService.register(
            db_session,
            test_clinic.id,
            case.id,
            OrthoControlCreate(procedures=[], appointment_id=uuid4()),
            performed_by=doc.id,
        )


@pytest.mark.asyncio
async def test_list_overdue_and_settings_update(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    doc = await _professional(db_session, test_clinic.id)
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await db_session.commit()

    # Control due 6 weeks ago → overdue.
    past = datetime.now(UTC) - timedelta(weeks=10)
    db_session.add(
        OrthoControl(
            clinic_id=test_clinic.id,
            case_id=case.id,
            performed_at=past,
            performed_by=doc.id,
            procedures=[],
            next_control_weeks=4,
        )
    )
    await db_session.commit()

    overdue = await OrthoCaseService.list_overdue(db_session, test_clinic.id)
    assert [c.id for c, _ in overdue] == [case.id]

    # The tool reports the full total even when the limit truncates rows.
    from app.core.agents import AgentContext, AgentMode, tool_registry
    from app.modules.orthodontics.tools import (
        ListOverdueOrthoControlsArgs,
        _list_overdue_ortho_controls,
    )

    case2, _ = await OrthoCaseService.create(
        db_session, test_clinic.id, _case_data(test_patient.id)
    )
    await db_session.commit()
    past2 = datetime.now(UTC) - timedelta(weeks=12)
    db_session.add(
        OrthoControl(
            clinic_id=test_clinic.id,
            case_id=case2.id,
            performed_at=past2,
            performed_by=doc.id,
            procedures=[],
            next_control_weeks=4,
        )
    )
    await db_session.commit()
    ctx = AgentContext(
        agent_id=uuid4(),
        session_id=uuid4(),
        clinic_id=test_clinic.id,
        mode=AgentMode.SUPERVISED,
        permissions=["orthodontics.cases.read"],
        tools=tool_registry,
        db=db_session,
    )
    result = await _list_overdue_ortho_controls(ctx, ListOverdueOrthoControlsArgs(limit=1))
    assert result["total"] == 2
    assert len(result["cases"]) == 1

    settings = await OrthoSettingsService.update(
        db_session, test_clinic.id, ["NiTi .014", "  ", "Steel .016"], ["ipr"]
    )
    await db_session.commit()
    assert settings.wires == ["NiTi .014", "Steel .016"]
    assert settings.procedures == ["ipr"]


@pytest.mark.asyncio
async def test_http_codes(client, auth_headers, test_patient):
    # 201 create, 200 get, 201 control, 422 bogus enum, 404 unknown.
    response = await client.post(
        "/api/v1/orthodontics/cases",
        json={"patient_id": str(test_patient.id), "appliance_type": "aligners"},
        headers=auth_headers,
    )
    assert response.status_code == 201
    case_id = response.json()["data"]["id"]

    response = await client.get(f"/api/v1/orthodontics/cases/{case_id}", headers=auth_headers)
    assert response.status_code == 200
    # The inbox needs to tell cases apart: the patient's name rides along.
    assert response.json()["data"]["patient_name"] == test_patient.full_name

    response = await client.post(
        f"/api/v1/orthodontics/cases/{case_id}/controls",
        json={"procedures": ["ipr"], "aligner_number": 3},
        headers=auth_headers,
    )
    assert response.status_code == 201

    response = await client.post(
        f"/api/v1/orthodontics/cases/{case_id}/status",
        json={"status": "bogus"},
        headers=auth_headers,
    )
    assert response.status_code == 422

    response = await client.get(f"/api/v1/orthodontics/cases/{uuid4()}", headers=auth_headers)
    assert response.status_code == 404

    # Slice-b: plan link validation + installments without a link.
    response = await client.post(
        f"/api/v1/orthodontics/cases/{case_id}/plan-link",
        json={"treatment_plan_id": str(uuid4()), "plan_item_id": str(uuid4())},
        headers=auth_headers,
    )
    assert response.status_code == 400

    response = await client.get(
        f"/api/v1/orthodontics/cases/{case_id}/installments", headers=auth_headers
    )
    assert response.status_code == 400

    response = await client.post(
        f"/api/v1/orthodontics/cases/{case_id}/schedule",
        json={"down_payment": 200, "months": 2, "monthly_amount": 100},
        headers=auth_headers,
    )
    assert response.status_code == 400

    # Follow-ups: settings PUT round-trips the chip catalogs.
    response = await client.get("/api/v1/orthodontics/settings", headers=auth_headers)
    assert response.status_code == 200
    assert len(response.json()["data"]["wires"]) >= 10

    response = await client.put(
        "/api/v1/orthodontics/settings",
        json={"wires": ["NiTi .014"], "procedures": ["ipr", "power_chain"]},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["data"]["wires"] == ["NiTi .014"]


async def test_illegal_transition_refused(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await db_session.commit()
    await OrthoCaseService.change_status(
        db_session, test_clinic.id, case.id, "transferred_out", None
    )
    await db_session.commit()
    with pytest.raises(ValueError, match="Cannot move case from 'transferred_out' to 'paused'"):
        await OrthoCaseService.change_status(db_session, test_clinic.id, case.id, "paused", None)


@pytest.mark.asyncio
async def test_reopen_keeps_finished_at(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await db_session.commit()
    finished, _ = await OrthoCaseService.change_status(
        db_session, test_clinic.id, case.id, "finished", None
    )
    await db_session.commit()
    first_finish = finished.finished_at
    assert first_finish is not None

    reopened, _ = await OrthoCaseService.change_status(
        db_session, test_clinic.id, case.id, "active", "patient returned"
    )
    await db_session.commit()
    assert reopened.status == "active"
    assert reopened.finished_at == first_finish
    assert reopened.reopened_at is not None
    assert reopened.reopened_at >= first_finish

    refinished, _ = await OrthoCaseService.change_status(
        db_session, test_clinic.id, case.id, "finished", None
    )
    await db_session.commit()
    assert refinished.finished_at > first_finish


@pytest.mark.asyncio
async def test_http_illegal_transition_is_400(client, auth_headers, test_patient):
    response = await client.post(
        "/api/v1/orthodontics/cases",
        json={"patient_id": str(test_patient.id), "appliance_type": "aligners"},
        headers=auth_headers,
    )
    assert response.status_code == 201
    case_id = response.json()["data"]["id"]

    response = await client.post(
        f"/api/v1/orthodontics/cases/{case_id}/status",
        json={"status": "transferred_out"},
        headers=auth_headers,
    )
    assert response.status_code == 200

    response = await client.post(
        f"/api/v1/orthodontics/cases/{case_id}/status",
        json={"status": "paused"},
        headers=auth_headers,
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_editing_a_control_refreshes_in_mouth_wires(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    control = await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(upper_wire="NiTi .014", lower_wire="NiTi .014"),
    )
    await OrthoControlService.update(
        db_session, test_clinic.id, control.id, OrthoControlUpdate(upper_wire="NiTi .016")
    )
    await db_session.refresh(case)
    assert case.current_upper_wire == "NiTi .016"
    assert case.current_lower_wire == "NiTi .014"


@pytest.mark.asyncio
async def test_duplicate_membership_rejected_for_control_registration(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    """Since core 0009 duplicates are impossible: the second membership
    row is rejected, and registration works with the single row (#590)."""
    from sqlalchemy.exc import IntegrityError

    doc = await _professional(db_session, test_clinic.id)
    # Plain ids first: the expected IntegrityError + rollback below
    # expires every ORM object in this shared session.
    doc_id = doc.id
    clinic_id = test_clinic.id
    patient_id = test_patient.id
    db_session.add(
        ClinicMembership(id=uuid4(), user_id=doc_id, clinic_id=clinic_id, role="dentist")
    )
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()
    case, _ = await OrthoCaseService.create(db_session, clinic_id, _case_data(patient_id))
    control = await OrthoControlService.register(
        db_session,
        clinic_id,
        case.id,
        OrthoControlCreate(procedures=["checkup"], next_control_weeks=4),
        performed_by=doc_id,
    )
    await db_session.commit()
    assert control.id is not None


def test_cleared_aligner_number_is_no_value():
    """A cleared aligner input sends "" -- it means "none", not a 422 (#740)."""
    assert OrthoControlCreate(aligner_number="").aligner_number is None
    update = OrthoControlUpdate(aligner_number="")
    assert update.aligner_number is None
    assert "aligner_number" in update.model_fields_set


@pytest.mark.asyncio
async def test_removing_the_linked_plan_item_unlinks_the_case(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    """``fk_ortho_cases_item`` had no ondelete, so removing the linked item
    from a draft plan failed with a 500 (#750)."""
    from app.modules.treatment_plan.service import TreatmentPlanService

    doc = await _professional(db_session, test_clinic.id)
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    plan, item = await _plan_with_item(db_session, test_clinic.id, test_patient.id, doc.id)
    await OrthoCaseService.link_plan(db_session, test_clinic.id, case.id, plan.id, item.id)
    await db_session.commit()

    assert await TreatmentPlanService.remove_item(
        db_session, test_clinic.id, plan.id, item.id, doc.id
    )
    await db_session.commit()
    await db_session.refresh(case)
    assert case.plan_item_id is None
    assert case.treatment_plan_id == plan.id


@pytest.mark.asyncio
async def test_case_creation_lands_on_the_patient_timeline(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    """The case events publish with ``db=db``, so the ficha entry commits with
    the case it describes instead of on a session of its own."""
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await db_session.commit()

    rows = (
        (
            await db_session.execute(
                select(PatientTimeline).where(
                    PatientTimeline.patient_id == test_patient.id,
                    PatientTimeline.event_type == EventType.ORTHODONTICS_CASE_CREATED,
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows) == 1
    assert rows[0].source_id == case.id


@pytest.mark.asyncio
async def test_case_timeline_entry_rolls_back_with_the_case(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    """Atomicity: if the request fails after the service returns, the ficha
    entry must not survive on its own.

    Before the handlers took ``db``, this entry was committed by its own
    session while the case it describes was still uncommitted — a failed
    request left a timeline entry pointing at a case that never existed.
    """
    patient_id = test_patient.id  # capture before the rollback expires the ORM object
    await OrthoCaseService.create(db_session, test_clinic.id, _case_data(patient_id))
    await db_session.rollback()  # the request abandoned after the service returned

    rows = (
        (
            await db_session.execute(
                select(PatientTimeline).where(
                    PatientTimeline.patient_id == patient_id,
                    PatientTimeline.event_type == EventType.ORTHODONTICS_CASE_CREATED,
                )
            )
        )
        .scalars()
        .all()
    )
    assert rows == []


@pytest.mark.asyncio
async def test_editing_a_control_keeps_the_registration_rules(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    """PATCH /controls/{id} enforces what registering a control does (#990):
    the appointment must be the case patient's, the session must belong to
    the linked plan item, and a finished / transferred-out case is closed."""
    from app.modules.agenda.models import Appointment
    from app.modules.patients.models import Patient

    doc = await _professional(db_session, test_clinic.id)
    other = Patient(clinic_id=test_clinic.id, first_name="Otra", last_name="Persona")
    db_session.add(other)
    await db_session.commit()
    start = datetime.now(UTC) + timedelta(days=1)
    foreign_visit = Appointment(
        clinic_id=test_clinic.id,
        patient_id=other.id,
        professional_id=doc.id,
        start_time=start,
        end_time=start + timedelta(minutes=30),
        status="scheduled",
    )
    db_session.add(foreign_visit)
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await db_session.commit()
    control = await OrthoControlService.register(
        db_session, test_clinic.id, case.id, OrthoControlCreate(upper_wire="NiTi .014")
    )
    await db_session.commit()
    # Capture: the rollbacks below expire the ORM instances (#188).
    clinic_id, case_id, control_id, visit_id = (
        test_clinic.id,
        case.id,
        control.id,
        foreign_visit.id,
    )

    with pytest.raises(ValueError, match="Invalid appointment"):
        await OrthoControlService.update(
            db_session,
            clinic_id,
            control_id,
            OrthoControlUpdate(appointment_id=visit_id),
        )
    await db_session.rollback()
    with pytest.raises(ValueError):
        await OrthoControlService.update(
            db_session, clinic_id, control_id, OrthoControlUpdate(session_id=uuid4())
        )
    await db_session.rollback()

    await OrthoCaseService.change_status(
        db_session, clinic_id, case_id, "transferred_out", "moved away"
    )
    await db_session.commit()
    with pytest.raises(ValueError, match="transferred_out"):
        await OrthoControlService.update(
            db_session, clinic_id, control_id, OrthoControlUpdate(notes="late edit")
        )
    await db_session.rollback()
    stored = await db_session.get(OrthoControl, control_id)
    assert stored.appointment_id is None
    assert stored.session_id is None
    assert stored.notes is None


@pytest.mark.asyncio
async def test_a_backdated_control_leaves_the_latest_in_charge(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    """An older control fills gaps only: the latest one keeps the wire it set
    and the next-control recall (#1007)."""
    from app.modules.recalls.models import Recall

    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    today = datetime(2026, 11, 20, 10, tzinfo=UTC)
    await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(performed_at=today, upper_wire="NiTi .018", next_control_weeks=6),
    )
    await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(
            performed_at=today - timedelta(days=60),
            upper_wire="NiTi .014",
            lower_wire="NiTi .012",
            next_control_weeks=4,
        ),
    )
    await db_session.refresh(case)
    assert case.current_upper_wire == "NiTi .018"
    assert case.current_lower_wire == "NiTi .012"  # never set by the later control
    due = await db_session.scalar(
        select(Recall.due_date).where(
            Recall.clinic_id == test_clinic.id,
            Recall.patient_id == test_patient.id,
            Recall.reason == "ortho_review",
        )
    )
    assert due == date(2027, 1, 1)


async def _review_due(db_session, clinic_id, patient_id):
    from app.modules.recalls.models import Recall

    return await db_session.scalar(
        select(Recall.due_date).where(
            Recall.clinic_id == clinic_id,
            Recall.patient_id == patient_id,
            Recall.reason == "ortho_review",
            Recall.status == "pending",
        )
    )


@pytest.mark.asyncio
async def test_editing_the_latest_control_interval_moves_the_recall(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    """PATCHing next_control_weeks re-runs the recall upsert (#1186)."""
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    today = datetime(2026, 11, 20, 10, tzinfo=UTC)
    control = await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(performed_at=today, next_control_weeks=4),
    )
    assert await _review_due(db_session, test_clinic.id, test_patient.id) == date(2026, 12, 18)

    await OrthoControlService.update(
        db_session, test_clinic.id, control.id, OrthoControlUpdate(next_control_weeks=8)
    )
    assert await _review_due(db_session, test_clinic.id, test_patient.id) == date(2027, 1, 15)
    assert await _recall_count(db_session, test_clinic.id, test_patient.id) == 1


@pytest.mark.asyncio
async def test_setting_an_interval_on_an_edit_creates_the_recall(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    today = datetime(2026, 11, 20, 10, tzinfo=UTC)
    control = await OrthoControlService.register(
        db_session, test_clinic.id, case.id, OrthoControlCreate(performed_at=today)
    )
    assert await _recall_count(db_session, test_clinic.id, test_patient.id) == 0

    await OrthoControlService.update(
        db_session, test_clinic.id, control.id, OrthoControlUpdate(next_control_weeks=6)
    )
    assert await _review_due(db_session, test_clinic.id, test_patient.id) == date(2027, 1, 1)


@pytest.mark.asyncio
async def test_editing_an_older_control_leaves_the_recall(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    today = datetime(2026, 11, 20, 10, tzinfo=UTC)
    older = await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(performed_at=today - timedelta(days=60), next_control_weeks=4),
    )
    await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(performed_at=today, next_control_weeks=4),
    )
    assert await _review_due(db_session, test_clinic.id, test_patient.id) == date(2026, 12, 18)

    await OrthoControlService.update(
        db_session, test_clinic.id, older.id, OrthoControlUpdate(next_control_weeks=12)
    )
    assert await _review_due(db_session, test_clinic.id, test_patient.id) == date(2026, 12, 18)


@pytest.mark.asyncio
async def test_editing_a_control_on_a_paused_case_creates_no_recall(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    today = datetime(2026, 11, 20, 10, tzinfo=UTC)
    control = await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(performed_at=today, next_control_weeks=4),
    )
    await OrthoCaseService.change_status(db_session, test_clinic.id, case.id, "paused", None)

    await OrthoControlService.update(
        db_session, test_clinic.id, control.id, OrthoControlUpdate(next_control_weeks=8)
    )
    assert await _review_due(db_session, test_clinic.id, test_patient.id) is None


@pytest.mark.asyncio
async def test_http_patch_control_interval_moves_the_recall(client, auth_headers, test_patient):
    created = await client.post(
        "/api/v1/orthodontics/cases",
        json={
            "patient_id": str(test_patient.id),
            "appliance_type": "brackets_metal",
            "start_date": "2026-01-15",
            "estimated_months": 18,
        },
        headers=auth_headers,
    )
    assert created.status_code in (200, 201), created.text
    case_id = created.json()["data"]["id"]
    control = await client.post(
        f"/api/v1/orthodontics/cases/{case_id}/controls",
        json={"performed_at": "2026-11-20T10:00:00Z", "next_control_weeks": 4},
        headers=auth_headers,
    )
    assert control.status_code in (200, 201), control.text
    patched = await client.patch(
        f"/api/v1/orthodontics/controls/{control.json()['data']['id']}",
        json={"next_control_weeks": 8},
        headers=auth_headers,
    )
    assert patched.status_code == 200, patched.text
    recalls = await client.get(f"/api/v1/recalls/patients/{test_patient.id}", headers=auth_headers)
    assert recalls.status_code == 200, recalls.text
    dues = [r["due_date"] for r in recalls.json()["data"] if r["reason"] == "ortho_review"]
    assert dues == ["2027-01-15"]


@pytest.mark.asyncio
async def test_next_due_counts_from_the_clinic_day_not_the_utc_day(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    """An evening control west of UTC is due 4 weeks from its local day."""
    test_clinic.timezone = "America/New_York"
    await db_session.commit()
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    # 20:30 on 30 Nov in New York is already 1 Dec in UTC.
    evening = datetime(2026, 12, 1, 1, 30, tzinfo=UTC)
    await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(performed_at=evening, next_control_weeks=4),
    )

    assert await _review_due(db_session, test_clinic.id, test_patient.id) == date(2026, 12, 28)
    cases = await OrthoCaseService.list_for_patient(db_session, test_clinic.id, test_patient.id)
    assert [a["next_due"] for _, a in cases] == [date(2026, 12, 28)]


async def _review_status(db_session, clinic_id, patient_id):
    from app.modules.recalls.models import Recall

    rows = await db_session.execute(
        select(Recall.status).where(
            Recall.clinic_id == clinic_id,
            Recall.patient_id == patient_id,
            Recall.reason == "ortho_review",
        )
    )
    return sorted(rows.scalars().all())


@pytest.mark.asyncio
@pytest.mark.parametrize("closing", ["paused", "finished", "transferred_out"])
async def test_closing_a_case_cancels_its_next_control_recall(
    db_session: AsyncSession, test_clinic: Clinic, test_patient, closing
):
    """A paused / finished / transferred-out case takes no controls, so its
    pending ortho_review recall left the patient on the call list (#1429)."""
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(
            performed_at=datetime(2026, 11, 20, 10, tzinfo=UTC), next_control_weeks=4
        ),
    )
    assert await _review_status(db_session, test_clinic.id, test_patient.id) == ["pending"]

    await OrthoCaseService.change_status(db_session, test_clinic.id, case.id, closing, None)
    assert await _review_status(db_session, test_clinic.id, test_patient.id) == ["cancelled"]


@pytest.mark.asyncio
async def test_closing_one_case_keeps_the_recall_of_another_open_case(
    db_session: AsyncSession, test_clinic: Clinic, test_patient
):
    """The recall is one row per patient; another open case still needs it."""
    first, _ = await OrthoCaseService.create(
        db_session, test_clinic.id, _case_data(test_patient.id)
    )
    second, _ = await OrthoCaseService.create(
        db_session, test_clinic.id, _case_data(test_patient.id)
    )
    await OrthoControlService.register(
        db_session,
        test_clinic.id,
        second.id,
        OrthoControlCreate(
            performed_at=datetime(2026, 11, 20, 10, tzinfo=UTC), next_control_weeks=4
        ),
    )

    await OrthoCaseService.change_status(db_session, test_clinic.id, first.id, "finished", None)
    assert await _review_due(db_session, test_clinic.id, test_patient.id) == date(2026, 12, 18)


@pytest.mark.asyncio
@pytest.mark.parametrize("stopped", ["paused", "finished"])
async def test_resuming_a_case_restores_the_recall(
    db_session: AsyncSession, test_clinic: Clinic, test_patient, stopped
):
    """paused / finished -> active brings the latest control's recall back (#1429)."""
    case, _ = await OrthoCaseService.create(db_session, test_clinic.id, _case_data(test_patient.id))
    await OrthoControlService.register(
        db_session,
        test_clinic.id,
        case.id,
        OrthoControlCreate(
            performed_at=datetime(2026, 11, 20, 10, tzinfo=UTC), next_control_weeks=4
        ),
    )
    await OrthoCaseService.change_status(db_session, test_clinic.id, case.id, stopped, None)
    assert await _review_due(db_session, test_clinic.id, test_patient.id) is None

    await OrthoCaseService.change_status(db_session, test_clinic.id, case.id, "active", None)
    assert await _review_due(db_session, test_clinic.id, test_patient.id) == date(2026, 12, 18)


@pytest.mark.asyncio
async def test_http_finished_case_leaves_the_call_list(client, auth_headers, test_patient):
    created = await client.post(
        "/api/v1/orthodontics/cases",
        json={"patient_id": str(test_patient.id), "appliance_type": "brackets_metal"},
        headers=auth_headers,
    )
    assert created.status_code in (200, 201), created.text
    case_id = created.json()["data"]["id"]
    control = await client.post(
        f"/api/v1/orthodontics/cases/{case_id}/controls",
        json={"next_control_weeks": 4},
        headers=auth_headers,
    )
    assert control.status_code == 201, control.text
    pending = await client.get("/api/v1/recalls/?status=pending", headers=auth_headers)
    assert pending.json()["total"] == 1

    closed = await client.post(
        f"/api/v1/orthodontics/cases/{case_id}/status",
        json={"status": "finished"},
        headers=auth_headers,
    )
    assert closed.status_code == 200, closed.text
    pending = await client.get("/api/v1/recalls/?status=pending", headers=auth_headers)
    assert pending.status_code == 200, pending.text
    assert pending.json()["total"] == 0


@pytest.mark.asyncio
async def test_ortho_schedule_coexists_with_plan_item_instalments(
    db_session: AsyncSession,
    test_clinic: Clinic,
    test_patient,
) -> None:
    """An ortho case linked to a plan item created with N instalments reads all N
    sessions and still validates totals when generating an ortho schedule (#1698)."""
    from app.core.auth.models import User
    from app.core.auth.service import hash_password
    from app.modules.catalog.models import TreatmentCatalogItem, TreatmentCategory, VatType
    from app.modules.odontogram.models import Treatment
    from app.modules.treatment_plan.service import TreatmentPlanService

    user = User(
        id=uuid4(),
        email=f"ortho-coexist-{uuid4().hex[:8]}@synthetic.test",
        password_hash=hash_password("SyntheticPass123!"),
        first_name="Ortho",
        last_name="Synthetic",
        is_active=True,
    )
    db_session.add(user)
    vat = VatType(clinic_id=test_clinic.id, names={"es": "Exento"}, rate=0.0, is_default=True)
    cat = TreatmentCategory(
        clinic_id=test_clinic.id, key="ortho_coexist", names={"es": "Ortodoncia"}
    )
    db_session.add_all([vat, cat])
    await db_session.flush()
    fee = TreatmentCatalogItem(
        clinic_id=test_clinic.id,
        category_id=cat.id,
        internal_code="ORTHO-CUOTA-COEXIST",
        names={"es": "Cuota mensual"},
        default_price=Decimal("120.00"),
        pricing_strategy="flat",
        treatment_scope="global_mouth",
        vat_type_id=vat.id,
        is_recurring=True,
    )
    db_session.add(fee)
    await db_session.flush()

    treatment = Treatment(
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        clinical_type="other",
        scope="global_mouth",
        catalog_item_id=fee.id,
        status="planned",
        recorded_at=datetime.now(UTC),
        price_snapshot=Decimal("120.00"),
    )
    db_session.add(treatment)
    await db_session.commit()

    clinic_id = test_clinic.id
    patient_id = test_patient.id
    plan = await TreatmentPlanService.create(
        db_session,
        clinic_id,
        user.id,
        {"patient_id": patient_id, "title": "Coexistence plan"},
    )
    item = await TreatmentPlanService.add_item(
        db_session,
        clinic_id,
        plan.id,
        {"treatment_id": treatment.id, "installments": 18},
    )
    assert len(item.sessions) == 18
    plan_id = plan.id
    item_id = item.id
    await db_session.commit()
    db_session.expire_all()

    case, _ = await OrthoCaseService.create(db_session, clinic_id, _case_data(patient_id))
    await OrthoCaseService.link_plan(db_session, clinic_id, case.id, plan_id, item_id)

    # Ortho reads the 18 instalment sessions seamlessly
    before = await OrthoCaseService.installments(db_session, clinic_id, case.id)
    assert before["pending_count"] == 18
    assert before["completed_count"] == 0
    assert sum((s["amount"] for s in before["sessions"]), Decimal("0")) == Decimal("2160.00")

    # Wrong total is still rejected by generate_schedule
    with pytest.raises(ValueError, match="does not match pending amount"):
        await OrthoCaseService.generate_schedule(
            db_session,
            clinic_id,
            case.id,
            down_payment=Decimal("0.00"),
            months=12,
            monthly_amount=Decimal("100.00"),
        )

    # Matching total replaces the 18 pending sessions cleanly
    after = await OrthoCaseService.generate_schedule(
        db_session,
        clinic_id,
        case.id,
        down_payment=Decimal("360.00"),
        months=18,
        monthly_amount=Decimal("100.00"),
    )
    assert after["pending_count"] == 19
    assert sum((s["amount"] for s in after["sessions"]), Decimal("0")) == Decimal("2160.00")
