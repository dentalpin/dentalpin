"""#1818: treatment corrections, permissions, production and transactional history."""

import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.auth.models import (
    Clinic,
    ClinicMembership,
    ClinicRoleOverride,
    Permission,
    Role,
    RolePermission,
    User,
)
from app.core.auth.permissions import get_role_permissions
from app.core.auth.rbac import invalidate_rbac_cache, resolve_granted_permissions
from app.core.auth.seed_rbac import seed_rbac
from app.core.auth.service import create_access_token, hash_password
from app.core.events import event_bus
from app.modules.billing.models import Invoice, InvoiceItem
from app.modules.odontogram.models import Treatment
from app.modules.patient_timeline.models import PatientTimeline
from app.modules.payments.models import PatientEarnedEntry
from tests.test_treatment_plan import (
    _activate_plan,
    _create_treatment,
    _ensure_clinic_and_patient,
    _seed_catalog_crown,
)


@pytest.fixture
async def setup(
    db_session: AsyncSession, auth_headers: dict[str, str], client: AsyncClient
) -> dict:
    await seed_rbac(db_session)
    await db_session.commit()
    invalidate_rbac_cache()
    ctx = await _ensure_clinic_and_patient(db_session, client, auth_headers)
    # _ensure_clinic_and_patient seeds the default user as "dentist"; promote
    # to "admin" so auth_headers exercises admin permissions by default.
    await db_session.execute(
        update(ClinicMembership)
        .where(
            ClinicMembership.user_id == UUID(ctx["user_id"]),
            ClinicMembership.clinic_id == UUID(ctx["clinic_id"]),
        )
        .values(role="admin")
    )
    await db_session.commit()
    invalidate_rbac_cache()
    ctx["crown_id"] = await _seed_catalog_crown(db_session, ctx["clinic_id"])
    return ctx


async def _create_member(
    db_session: AsyncSession,
    clinic_id: str,
    email: str,
    *,
    first_name: str = "Dra",
    last_name: str = "Demo",
    role: str = "dentist",
    is_professional: bool | None = None,
    is_active: bool = True,
) -> tuple[str, dict[str, str]]:
    user = User(
        id=uuid4(),
        email=email,
        password_hash=hash_password("TestPass123"),
        first_name=first_name,
        last_name=last_name,
        is_active=is_active,
    )
    db_session.add(user)
    await db_session.flush()
    prof_flag = (role in ("dentist", "hygienist")) if is_professional is None else is_professional
    db_session.add(
        ClinicMembership(
            id=uuid4(),
            user_id=user.id,
            clinic_id=UUID(clinic_id),
            role=role,
            is_professional=prof_flag,
        )
    )
    await db_session.commit()
    token = create_access_token(
        user_id=user.id,
        clinic_id=UUID(clinic_id),
    )
    return str(user.id), {"Authorization": f"Bearer {token}"}


async def _perform_treatment(
    client: AsyncClient, headers: dict[str, str], setup: dict, *, performed_by: str, tooth: int = 16
) -> str:
    tid = await _create_treatment(client, headers, setup, tooth_number=tooth)
    r = await client.patch(
        f"/api/v1/odontogram/treatments/{tid}/perform",
        headers=headers,
        json={"performed_by": performed_by},
    )
    assert r.status_code == 200, r.text
    return tid


async def _create_multi_session_plan(
    db_session: AsyncSession,
    client: AsyncClient,
    headers: dict[str, str],
    setup: dict,
    *,
    session_performers: list[str],
    tooth: int = 26,
    labels: list[str] | None = None,
) -> tuple[str, str, str, list[str]]:
    """Create an active plan with a multi-session item and complete every session."""
    plan_res = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=headers,
        json={"patient_id": setup["patient_id"], "title": "Plan multisesión sintético"},
    )
    assert plan_res.status_code == 201, plan_res.text
    plan_id = plan_res.json()["data"]["id"]

    tid = await _create_treatment(client, headers, setup, tooth_number=tooth)
    add_res = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
        headers=headers,
        json={"treatment_id": tid},
    )
    assert add_res.status_code == 201, add_res.text
    item_id = add_res.json()["data"]["id"]

    # Configure N sessions before activating the plan: update the initial
    # session and append any additional sessions via POST.
    existing_sessions = add_res.json()["data"]["sessions"]
    n = len(session_performers)
    per_amount = (Decimal("500.00") / n).quantize(Decimal("0.01"))
    first_sid = existing_sessions[0]["id"]
    upd_res = await client.put(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions/{first_sid}",
        headers=headers,
        json={"label": (labels[0] if labels else "Sesión 1"), "amount": str(per_amount)},
    )
    assert upd_res.status_code == 200, upd_res.text
    for i in range(1, n):
        add_s = await client.post(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions",
            headers=headers,
            json={
                "label": (labels[i] if labels else f"Sesión {i + 1}"),
                "amount": str(per_amount),
            },
        )
        assert add_s.status_code == 201, add_s.text
        upd_res = add_s
    session_ids = [s["id"] for s in upd_res.json()["data"]["sessions"]]

    await _activate_plan(client, headers, db_session, plan_id)

    for sid, prof_id in zip(session_ids, session_performers, strict=True):
        comp = await client.patch(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/sessions/{sid}/complete",
            headers=headers,
            json={"performed_by": prof_id},
        )
        assert comp.status_code == 200, comp.text

    return plan_id, item_id, tid, session_ids


# ============================================================================
# 1. RBAC & Permissions
# ============================================================================


@pytest.mark.asyncio
async def test_permission_seeded_and_listed_in_roles(
    client: AsyncClient, auth_headers: dict[str, str], setup: dict
) -> None:
    res = await client.get("/api/v1/roles", headers=auth_headers)
    assert res.status_code == 200, res.text
    roles_by_name = {r["name"]: r for r in res.json()["data"]}
    assert "*" in roles_by_name["admin"]["permissions"]
    assert "odontogram.treatments.reassign_performer" not in roles_by_name["dentist"]["permissions"]
    assert (
        "odontogram.treatments.reassign_performer" not in roles_by_name["assistant"]["permissions"]
    )

    cat_res = await client.get("/api/v1/roles/catalog", headers=auth_headers)
    assert cat_res.status_code == 200, cat_res.text
    codes = {p["code"] for p in cat_res.json()["data"]}
    assert "odontogram.treatments.reassign_performer" in codes

    me_res = await client.get("/api/v1/auth/me", headers=auth_headers)
    assert me_res.status_code == 200, me_res.text
    assert "odontogram.treatments.reassign_performer" in me_res.json()["data"]["permissions"]


@pytest.mark.asyncio
async def test_permission_gating_admin_vs_dentist_assistant_and_override(
    client: AsyncClient,
    auth_headers: dict[str, str],
    setup: dict,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "RBAC_FROM_DB", True)
    invalidate_rbac_cache()
    dr_a, dr_a_headers = await _create_member(
        db_session, setup["clinic_id"], "dra@demo.test", last_name="Uno", role="dentist"
    )
    dr_b, _ = await _create_member(
        db_session, setup["clinic_id"], "drb@demo.test", last_name="Dos", role="dentist"
    )
    _, asst_headers = await _create_member(
        db_session,
        setup["clinic_id"],
        "asst@demo.test",
        first_name="Aux",
        last_name="Demo",
        role="assistant",
        is_professional=False,
    )

    tid = await _perform_treatment(client, auth_headers, setup, performed_by=dr_a)

    # Dentist and assistant are denied by default.
    for headers in (dr_a_headers, asst_headers):
        r1 = await client.patch(
            f"/api/v1/odontogram/treatments/{tid}/performer",
            headers=headers,
            json={"performed_by": dr_b},
        )
        assert r1.status_code == 403

    # Grant override to assistant role -> assistant succeeds, dentist still denied.
    perm = (
        await db_session.execute(
            select(Permission).where(Permission.code == "odontogram.treatments.reassign_performer")
        )
    ).scalar_one()
    asst_role = (
        await db_session.execute(
            select(Role).where(Role.name == "assistant", Role.clinic_id.is_(None))
        )
    ).scalar_one()
    db_session.add(
        ClinicRoleOverride(
            clinic_id=UUID(setup["clinic_id"]),
            role_id=asst_role.id,
            permission_id=perm.id,
            granted=True,
        )
    )
    await db_session.commit()
    invalidate_rbac_cache()

    ok_asst = await client.patch(
        f"/api/v1/odontogram/treatments/{tid}/performer",
        headers=asst_headers,
        json={"performed_by": dr_b},
    )
    assert ok_asst.status_code == 200, ok_asst.text
    assert ok_asst.json()["data"]["performed_by"] == dr_b

    still_denied_dentist = await client.patch(
        f"/api/v1/odontogram/treatments/{tid}/performer",
        headers=dr_a_headers,
        json={"performed_by": dr_a},
    )
    assert still_denied_dentist.status_code == 403


# ============================================================================
# 2. Single-shot reassignment, idempotency, invoicing, timeline & reports
# ============================================================================


@pytest.mark.asyncio
async def test_single_shot_reassign_updates_treatment_ledger_report_and_timeline(
    client: AsyncClient,
    auth_headers: dict[str, str],
    setup: dict,
    db_session: AsyncSession,
) -> None:
    dr_a, _ = await _create_member(
        db_session, setup["clinic_id"], "dra1@demo.test", first_name="Clara", last_name="Uno"
    )
    dr_b, _ = await _create_member(
        db_session, setup["clinic_id"], "drb1@demo.test", first_name="Diego", last_name="Dos"
    )

    tid = await _perform_treatment(client, auth_headers, setup, performed_by=dr_a)
    today = datetime.now(UTC).date().isoformat()

    # Before reassignment: report attributes revenue to Dr A.
    rep_before = await client.get(
        f"/api/v1/payments/reports/by-professional?date_from={today}&date_to={today}",
        headers=auth_headers,
    )
    assert rep_before.status_code == 200
    by_prof_before = {r["professional_id"]: r for r in rep_before.json()["data"]}
    assert dr_a in by_prof_before
    assert dr_b not in by_prof_before

    captured: list[dict] = []

    async def on_evt(payload: dict) -> None:
        captured.append(payload)

    event_bus.subscribe("odontogram.treatment.performer_changed", on_evt)
    try:
        res = await client.patch(
            f"/api/v1/odontogram/treatments/{tid}/performer",
            headers=auth_headers,
            json={"performed_by": dr_b},
        )
    finally:
        event_bus.unsubscribe("odontogram.treatment.performer_changed", on_evt)

    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["performed_by"] == dr_b
    assert data["performed_by_name"] == "Diego Dos"
    # performed_recorded_by is unchanged (the admin who recorded it).
    assert data["recorded_by"] == setup["user_id"]

    # Event published with exact payload.
    assert len(captured) == 1
    assert captured[0]["treatment_id"] == tid
    assert "source_session_id" not in captured[0]
    assert captured[0]["old_performed_by"] == dr_a
    assert captured[0]["new_performed_by"] == dr_b
    assert captured[0]["changed_by"] == setup["user_id"]

    # Earned ledger updated in place (amount untouched).
    entry = (
        await db_session.execute(
            select(PatientEarnedEntry).where(
                PatientEarnedEntry.treatment_id == UUID(tid),
                PatientEarnedEntry.source_session_id.is_(None),
            )
        )
    ).scalar_one()
    assert str(entry.professional_id) == dr_b
    assert entry.amount == Decimal("500.00")

    # Timeline entry recorded.
    tl_rows = (
        (
            await db_session.execute(
                select(PatientTimeline).where(
                    PatientTimeline.patient_id == UUID(setup["patient_id"]),
                    PatientTimeline.event_type == "odontogram.treatment.performer_changed",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(tl_rows) == 1
    assert "Clara Uno" in tl_rows[0].title
    assert "Diego Dos" in tl_rows[0].title

    # Report after reassignment attributes revenue to Dr B.
    rep_after = await client.get(
        f"/api/v1/payments/reports/by-professional?date_from={today}&date_to={today}",
        headers=auth_headers,
    )
    assert rep_after.status_code == 200
    by_prof_after = {r["professional_id"]: r for r in rep_after.json()["data"]}
    assert dr_b in by_prof_after
    assert dr_a not in by_prof_after

    # Idempotent: same professional -> 200, no new timeline entry.
    idem = await client.patch(
        f"/api/v1/odontogram/treatments/{tid}/performer",
        headers=auth_headers,
        json={"performed_by": dr_b},
    )
    assert idem.status_code == 200
    tl_after_idem = (
        (
            await db_session.execute(
                select(PatientTimeline).where(
                    PatientTimeline.patient_id == UUID(setup["patient_id"]),
                    PatientTimeline.event_type == "odontogram.treatment.performer_changed",
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(tl_after_idem) == 1


@pytest.mark.asyncio
async def test_reassign_allowed_when_treatment_is_invoiced_without_changing_amounts(
    client: AsyncClient,
    auth_headers: dict[str, str],
    setup: dict,
    db_session: AsyncSession,
) -> None:
    dr_a, _ = await _create_member(db_session, setup["clinic_id"], "inv_a@demo.test")
    dr_b, _ = await _create_member(db_session, setup["clinic_id"], "inv_b@demo.test")
    tid = await _perform_treatment(client, auth_headers, setup, performed_by=dr_a)

    # Create an issued invoice for the patient covering the performed treatment.
    inv = Invoice(
        id=uuid4(),
        clinic_id=UUID(setup["clinic_id"]),
        patient_id=UUID(setup["patient_id"]),
        invoice_number="F-2026-0001",
        status="issued",
        issue_date=datetime.now(UTC).date(),
        subtotal=Decimal("500.00"),
        total=Decimal("500.00"),
        created_by=UUID(setup["user_id"]),
    )
    db_session.add(inv)
    await db_session.flush()
    db_session.add(
        InvoiceItem(
            id=uuid4(),
            invoice_id=inv.id,
            clinic_id=UUID(setup["clinic_id"]),
            catalog_item_id=UUID(setup["crown_id"]),
            description="Corona cerámica",
            quantity=1,
            unit_price=Decimal("500.00"),
            line_subtotal=Decimal("500.00"),
            line_total=Decimal("500.00"),
        )
    )
    await db_session.commit()

    res = await client.patch(
        f"/api/v1/odontogram/treatments/{tid}/performer",
        headers=auth_headers,
        json={"performed_by": dr_b},
    )
    assert res.status_code == 200, res.text
    assert res.json()["data"]["performed_by"] == dr_b
    assert Decimal(res.json()["data"]["price_snapshot"]) == Decimal("500.00")


@pytest.mark.asyncio
async def test_reassign_errors_409_422_404_and_other_tenant(
    client: AsyncClient,
    auth_headers: dict[str, str],
    setup: dict,
    db_session: AsyncSession,
) -> None:
    dr_a, _ = await _create_member(db_session, setup["clinic_id"], "err_a@demo.test")
    rec_id, _ = await _create_member(
        db_session,
        setup["clinic_id"],
        "rec@demo.test",
        role="receptionist",
        is_professional=False,
    )
    inactive_dr, _ = await _create_member(
        db_session,
        setup["clinic_id"],
        "inactive@demo.test",
        role="dentist",
        is_active=False,
    )

    # Planned (not performed) -> 409.
    planned_tid = await _create_treatment(client, auth_headers, setup, tooth_number=17)
    r_409 = await client.patch(
        f"/api/v1/odontogram/treatments/{planned_tid}/performer",
        headers=auth_headers,
        json={"performed_by": dr_a},
    )
    assert r_409.status_code == 409

    # Performed treatment with invalid performers -> 422.
    perf_tid = await _perform_treatment(client, auth_headers, setup, performed_by=dr_a, tooth=18)
    for bad_prof in (rec_id, inactive_dr, str(uuid4())):
        r_422 = await client.patch(
            f"/api/v1/odontogram/treatments/{perf_tid}/performer",
            headers=auth_headers,
            json={"performed_by": bad_prof},
        )
        assert r_422.status_code == 422

    # Non-existent treatment -> 404.
    r_404 = await client.patch(
        f"/api/v1/odontogram/treatments/{uuid4()}/performer",
        headers=auth_headers,
        json={"performed_by": dr_a},
    )
    assert r_404.status_code == 404

    # Other tenant -> 404.
    other_clinic = Clinic(
        id=uuid4(),
        name="Otra Clínica",
        tax_id="B22222222",
        address={"street": "a", "city": "b"},
        settings={"slot_duration_min": 15},
    )
    db_session.add(other_clinic)
    await db_session.flush()
    other_admin, other_headers = await _create_member(
        db_session,
        str(other_clinic.id),
        "other_admin@demo.test",
        role="admin",
        is_professional=True,
    )
    r_tenant = await client.patch(
        f"/api/v1/odontogram/treatments/{perf_tid}/performer",
        headers=other_headers,
        json={"performed_by": other_admin},
    )
    assert r_tenant.status_code == 404


# ============================================================================
# 3. Multi-session & orthodontics monthly sessions + legacy NULL professional
# ============================================================================


@pytest.mark.asyncio
async def test_treatment_correction_rejects_session_and_preserves_every_session(
    client: AsyncClient,
    auth_headers: dict[str, str],
    setup: dict,
    db_session: AsyncSession,
) -> None:
    dr_1, _ = await _create_member(db_session, setup["clinic_id"], "s_dr1@demo.test", last_name="1")
    dr_2, _ = await _create_member(db_session, setup["clinic_id"], "s_dr2@demo.test", last_name="2")
    dr_3, _ = await _create_member(db_session, setup["clinic_id"], "s_dr3@demo.test", last_name="3")
    dr_4, _ = await _create_member(db_session, setup["clinic_id"], "s_dr4@demo.test", last_name="4")

    _plan_id, _item_id, tid, session_ids = await _create_multi_session_plan(
        db_session,
        client,
        auth_headers,
        setup,
        session_performers=[dr_1, dr_2, dr_3],
        labels=["Mensualidad 1", "Mensualidad 2", "Mensualidad 3"],
    )

    # An old client must never silently change the parent instead of a session.
    rejected = await client.patch(
        f"/api/v1/odontogram/treatments/{tid}/performer",
        headers=auth_headers,
        json={"performed_by": dr_4, "source_session_id": session_ids[1]},
    )
    assert rejected.status_code == 422

    # Now reassign the treatment itself (source_session_id=None) -> NEVER touches the 3 session rows!
    r_treat = await client.patch(
        f"/api/v1/odontogram/treatments/{tid}/performer",
        headers=auth_headers,
        json={"performed_by": dr_4},
    )
    assert r_treat.status_code == 200, r_treat.text
    assert r_treat.json()["data"]["performed_by"] == dr_4

    db_session.expire_all()
    entries_after_treat = {
        str(e.source_session_id): str(e.professional_id)
        for e in (
            await db_session.execute(
                select(PatientEarnedEntry).where(PatientEarnedEntry.treatment_id == UUID(tid))
            )
        )
        .scalars()
        .all()
    }
    assert entries_after_treat == {
        session_ids[0]: dr_1,
        session_ids[1]: dr_2,
        session_ids[2]: dr_3,
    }


def test_odontogram_has_no_ledger_or_scheduling_dependencies():
    root = Path(__file__).parents[1] / "app/modules/odontogram"
    forbidden = re.compile(r"\b(payments|agenda|patient_earned_entries|appointments)\b", re.I)
    for path in root.rglob("*.py"):
        assert not forbidden.search(path.read_text()), path


@pytest.mark.asyncio
async def test_dentist_retains_exactly_five_grants_after_upgrade(setup, db_session):
    expected = {
        "odontogram.read",
        "odontogram.write",
        "odontogram.treatments.read",
        "odontogram.treatments.write",
        "odontogram.treatments.price_override",
    }
    assert {p for p in get_role_permissions("dentist") if p.startswith("odontogram.")} == expected
    # Simulate the former persisted wildcard, then run the same reconciliation as startup.
    role_id = await db_session.scalar(
        select(Role.id).where(Role.name == "dentist", Role.clinic_id.is_(None))
    )
    wildcard = await db_session.scalar(
        select(Permission.id).where(Permission.code == "odontogram.*")
    )
    db_session.add(RolePermission(id=uuid4(), role_id=role_id, permission_id=wildcard))
    await db_session.flush()
    await seed_rbac(db_session)
    granted = await resolve_granted_permissions(db_session, UUID(setup["clinic_id"]), "dentist")
    assert {p for p in granted if p.startswith("odontogram.")} == expected


@pytest.mark.asyncio
async def test_transactional_handler_failure_rolls_back_correction(
    client, auth_headers, setup, db_session
):
    original, _ = await _create_member(db_session, setup["clinic_id"], "old@demo.test")
    target, _ = await _create_member(db_session, setup["clinic_id"], "new@demo.test")
    tid = await _perform_treatment(client, auth_headers, setup, performed_by=original)
    event = "odontogram.treatment.performer_changed"

    async def fail(data, *, db):
        raise RuntimeError("handler failed")

    event_bus.subscribe(event, fail)
    try:
        # The HTTP fixture shares a session. Model the request boundary with a savepoint.
        with pytest.raises(RuntimeError, match="handler failed"):
            async with db_session.begin_nested():
                await client.patch(
                    f"/api/v1/odontogram/treatments/{tid}/performer",
                    headers=auth_headers,
                    json={"performed_by": target},
                )
    finally:
        event_bus.unsubscribe(event, fail)

    clinic_id = UUID(setup["clinic_id"])
    treatment_id = UUID(tid)
    assert await db_session.scalar(
        select(Treatment.performed_by).where(
            Treatment.clinic_id == clinic_id, Treatment.id == treatment_id
        )
    ) == UUID(original)
    assert await db_session.scalar(
        select(PatientEarnedEntry.professional_id).where(
            PatientEarnedEntry.clinic_id == clinic_id,
            PatientEarnedEntry.treatment_id == treatment_id,
        )
    ) == UUID(original)
    assert (
        await db_session.scalar(
            select(PatientTimeline.id).where(
                PatientTimeline.clinic_id == clinic_id, PatientTimeline.event_type == event
            )
        )
        is None
    )
