"""#1606: choose who performed a treatment ("Realizado por").

The performer (``performed_by``) can differ from the user who records it
(``recorded_by``). Synthetic data only.
"""

from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.service import hash_password
from app.core.events import event_bus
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
    ctx = await _ensure_clinic_and_patient(db_session, client, auth_headers)
    ctx["crown_id"] = await _seed_catalog_crown(db_session, ctx["clinic_id"])
    return ctx


async def _member(
    db_session: AsyncSession,
    clinic_id: str,
    email: str,
    role: str = "dentist",
    is_active: bool = True,
) -> str:
    user = User(
        id=uuid4(),
        email=email,
        password_hash=hash_password("TestPass123"),
        first_name="Dr",
        last_name=email.split("@")[0],
        is_active=is_active,
    )
    db_session.add(user)
    await db_session.flush()
    db_session.add(ClinicMembership(id=uuid4(), user_id=user.id, clinic_id=clinic_id, role=role))
    await db_session.commit()
    return str(user.id)


async def _perform(client, headers, treatment_id: str, **body):
    return await client.patch(
        f"/api/v1/odontogram/treatments/{treatment_id}/perform", headers=headers, json=body
    )


async def _plan_with_item(
    client, headers, setup, assigned: str | None = None, tooth: int = 16
) -> tuple[str, str, str]:
    plan = await client.post(
        "/api/v1/treatment_plan/treatment-plans",
        headers=headers,
        json={"patient_id": setup["patient_id"], "title": "Performer plan"},
    )
    plan_id = plan.json()["data"]["id"]
    treatment_id = await _create_treatment(client, headers, setup, tooth_number=tooth)
    body: dict = {"treatment_id": treatment_id}
    if assigned:
        body["assigned_professional_id"] = assigned
    add = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items", headers=headers, json=body
    )
    assert add.status_code == 201, add.text
    return plan_id, add.json()["data"]["id"], treatment_id


@pytest.mark.asyncio
async def test_perform_unchanged_when_professional_marks_it_themself(
    client: AsyncClient, auth_headers: dict, setup: dict
) -> None:
    tid = await _create_treatment(client, auth_headers, setup)
    r = await _perform(client, auth_headers, tid)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["performed_by"] == setup["user_id"]
    # Same person: no separate recorder shown.
    assert data["recorded_by_name"] is None


@pytest.mark.asyncio
async def test_perform_with_explicit_performer_keeps_recorder(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    other = await _member(db_session, setup["clinic_id"], "ana@test.com")
    tid = await _create_treatment(client, auth_headers, setup)
    events: list[dict] = []

    async def capture(payload: dict) -> None:
        events.append(payload)

    event_bus.subscribe("odontogram.treatment.performed", capture)
    try:
        r = await _perform(client, auth_headers, tid, performed_by=other)
    finally:
        event_bus.unsubscribe("odontogram.treatment.performed", capture)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["performed_by"] == other
    assert data["performed_by_name"] == "Dr ana"
    assert data["recorded_by"] == setup["user_id"]
    assert data["recorded_by_name"] == "Test User"
    assert events[0]["performed_by"] == other
    assert events[0]["recorded_by"] == setup["user_id"]


@pytest.mark.asyncio
async def test_perform_rejects_performer_from_another_clinic(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    foreign_clinic = Clinic(id=uuid4(), name="Other", tax_id="B22222222", address={}, settings={})
    db_session.add(foreign_clinic)
    await db_session.flush()
    foreign = await _member(db_session, str(foreign_clinic.id), "far@test.com")
    tid = await _create_treatment(client, auth_headers, setup)
    r = await _perform(client, auth_headers, tid, performed_by=foreign)
    assert r.status_code == 422, r.text
    # Nothing was written.
    got = await client.get(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert got.json()["data"]["status"] == "planned"


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["receptionist", "inactive"])
async def test_perform_rejects_non_professional_or_inactive(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession, kind: str
) -> None:
    if kind == "receptionist":
        who = await _member(db_session, setup["clinic_id"], "rec@test.com", role="receptionist")
    else:
        who = await _member(db_session, setup["clinic_id"], "gone@test.com", is_active=False)
    tid = await _create_treatment(client, auth_headers, setup)
    r = await _perform(client, auth_headers, tid, performed_by=who)
    assert r.status_code == 422, r.text


@pytest.mark.asyncio
async def test_cannot_remark_as_performed_with_another_performer(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    other = await _member(db_session, setup["clinic_id"], "bea@test.com")
    tid = await _create_treatment(client, auth_headers, setup)
    assert (await _perform(client, auth_headers, tid)).status_code == 200
    r = await _perform(client, auth_headers, tid, performed_by=other)
    assert r.status_code == 409, r.text
    got = await client.get(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert got.json()["data"]["performed_by"] == setup["user_id"]


@pytest.mark.asyncio
async def test_create_and_update_accept_performer(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    other = await _member(db_session, setup["clinic_id"], "cris@test.com")
    created = await client.post(
        f"/api/v1/odontogram/patients/{setup['patient_id']}/treatments",
        headers=auth_headers,
        json={
            "catalog_item_id": setup["crown_id"],
            "tooth_numbers": [11],
            "status": "performed",
            "performed_by": other,
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["data"]["performed_by"] == other

    tid = await _create_treatment(client, auth_headers, setup, tooth_number=21)
    updated = await client.put(
        f"/api/v1/odontogram/treatments/{tid}",
        headers=auth_headers,
        json={"status": "performed", "performed_by": other},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["performed_by"] == other

    bad = await client.put(
        f"/api/v1/odontogram/treatments/{await _create_treatment(client, auth_headers, setup, 22)}",
        headers=auth_headers,
        json={"status": "performed", "performed_by": str(uuid4())},
    )
    assert bad.status_code == 422, bad.text


@pytest.mark.asyncio
async def test_plan_item_default_is_assigned_professional(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    assigned = await _member(db_session, setup["clinic_id"], "dan@test.com")
    plan_id, item_id, tid = await _plan_with_item(client, auth_headers, setup, assigned=assigned)
    await _activate_plan(client, auth_headers, db_session, plan_id)
    r = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/complete",
        headers=auth_headers,
        json={},
    )
    assert r.status_code == 200, r.text
    got = await client.get(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    data = got.json()["data"]
    assert data["performed_by"] == assigned
    assert data["recorded_by"] == setup["user_id"]


@pytest.mark.asyncio
async def test_plan_item_explicit_performer_wins_and_is_validated(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    assigned = await _member(db_session, setup["clinic_id"], "eli@test.com")
    chosen = await _member(db_session, setup["clinic_id"], "fer@test.com")
    plan_id, item_id, tid = await _plan_with_item(client, auth_headers, setup, assigned=assigned)
    await _activate_plan(client, auth_headers, db_session, plan_id)
    url = f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/complete"

    bad = await client.patch(url, headers=auth_headers, json={"performed_by": str(uuid4())})
    assert bad.status_code == 422, bad.text

    ok = await client.patch(url, headers=auth_headers, json={"performed_by": chosen})
    assert ok.status_code == 200, ok.text
    got = await client.get(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert got.json()["data"]["performed_by"] == chosen


@pytest.mark.asyncio
async def test_plan_item_without_assignee_falls_back_to_current_professional(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    plan_id, item_id, tid = await _plan_with_item(client, auth_headers, setup)
    await _activate_plan(client, auth_headers, db_session, plan_id)
    r = await client.patch(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/complete",
        headers=auth_headers,
        json={},
    )
    assert r.status_code == 200, r.text
    got = await client.get(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert got.json()["data"]["performed_by"] == setup["user_id"]


@pytest.mark.asyncio
async def test_bulk_complete_with_per_item_performers(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    """The follow-up prompt completes several items; each carries its own performer."""
    a = await _member(db_session, setup["clinic_id"], "gus@test.com")
    b = await _member(db_session, setup["clinic_id"], "hana@test.com")
    plan_id, item1, t1 = await _plan_with_item(client, auth_headers, setup, tooth=16)
    t2 = await _create_treatment(client, auth_headers, setup, tooth_number=17)
    add = await client.post(
        f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items",
        headers=auth_headers,
        json={"treatment_id": t2},
    )
    item2 = add.json()["data"]["id"]
    await _activate_plan(client, auth_headers, db_session, plan_id)
    for item, who in ((item1, a), (item2, b)):
        r = await client.patch(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item}/complete",
            headers=auth_headers,
            json={"performed_by": who},
        )
        assert r.status_code == 200, r.text
    got1 = await client.get(f"/api/v1/odontogram/treatments/{t1}", headers=auth_headers)
    got2 = await client.get(f"/api/v1/odontogram/treatments/{t2}", headers=auth_headers)
    assert got1.json()["data"]["performed_by"] == a
    assert got2.json()["data"]["performed_by"] == b


@pytest.mark.asyncio
async def test_session_event_carries_performer_and_recorder(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    other = await _member(db_session, setup["clinic_id"], "ivo@test.com")
    plan_id, item_id, _ = await _plan_with_item(client, auth_headers, setup)
    await _activate_plan(client, auth_headers, db_session, plan_id)
    events: list[dict] = []

    async def capture(payload: dict) -> None:
        events.append(payload)

    event_bus.subscribe("treatment_plan.item_session_completed", capture)
    try:
        r = await client.patch(
            f"/api/v1/treatment_plan/treatment-plans/{plan_id}/items/{item_id}/complete",
            headers=auth_headers,
            json={"performed_by": other},
        )
    finally:
        event_bus.unsubscribe("treatment_plan.item_session_completed", capture)
    assert r.status_code == 200, r.text
    assert events[0]["performed_by"] == other
    assert events[0]["recorded_by"] == setup["user_id"]
    UUID(events[0]["performed_by"])


@pytest.mark.asyncio
async def test_resolve_performer_default_order(db_session: AsyncSession, setup: dict) -> None:
    from app.modules.odontogram.service import resolve_performer

    clinic = UUID(setup["clinic_id"])
    me = UUID(setup["user_id"])
    assigned = UUID(await _member(db_session, setup["clinic_id"], "jo@test.com"))
    appt = UUID(await _member(db_session, setup["clinic_id"], "kim@test.com"))
    rec = UUID(await _member(db_session, setup["clinic_id"], "lu@test.com", role="receptionist"))

    # assigned professional beats the appointment's, which beats the user.
    assert await resolve_performer(db_session, clinic, me, None, (assigned, appt)) == assigned
    assert await resolve_performer(db_session, clinic, me, None, (None, appt)) == appt
    # Unusable fallbacks (non professional, unknown) are skipped.
    assert await resolve_performer(db_session, clinic, me, None, (rec, uuid4())) == me
    # A non-professional user is still recorded as before.
    assert await resolve_performer(db_session, clinic, rec, None, ()) == rec


@pytest.mark.asyncio
async def test_earned_entry_is_attributed_to_the_chosen_performer(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    """/reports/by-professional groups on the earned entry's professional_id."""
    from sqlalchemy import select

    from app.modules.payments.models import PatientEarnedEntry

    other = await _member(db_session, setup["clinic_id"], "mia@test.com")
    tid = await _create_treatment(client, auth_headers, setup)
    r = await _perform(client, auth_headers, tid, performed_by=other)
    assert r.status_code == 200, r.text
    db_session.expire_all()
    rows = (
        (
            await db_session.execute(
                select(PatientEarnedEntry).where(PatientEarnedEntry.treatment_id == UUID(tid))
            )
        )
        .scalars()
        .all()
    )
    assert rows, "perform should book an earned entry"
    assert {str(row.professional_id) for row in rows} == {other}
