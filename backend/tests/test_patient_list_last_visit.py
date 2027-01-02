"""``last_visit`` ordering counts completed appointments only.

The patient list's ``last_visit`` sort and ``get_recent_patients`` used
``MAX(start_time)`` over *any* appointment, so a future booking or a
cancellation ranked a patient as recently seen — disagreeing with the
patient-summary last-visit card, which shows the last **completed**
appointment (PR #251 review). Both now share the completed-only
definition.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.patients.models import Patient
from app.modules.patients.service import PatientService
from tests.test_appointment_transitions import _mkapt, _mkworld


async def _world_with_three_patients(db: AsyncSession) -> tuple[dict[str, UUID], list[Patient]]:
    """A (from _mkworld), B and C in one clinic.

    - A: completed visit on May 2 → most recent actual visit.
    - B: completed visit on May 1, plus a *scheduled* appointment far in
      the future — under MAX(start_time) over any status B would
      outrank A.
    - C: only a scheduled appointment — never visited.
    """
    world = await _mkworld(db)
    extra = [
        Patient(id=uuid4(), clinic_id=world["clinic_id"], first_name=fn, last_name="Paciente")
        for fn in ("Berta", "Carla")
    ]
    db.add_all(extra)
    await db.commit()
    b, c = extra

    await _mkapt(db, world, start=datetime(2026, 5, 2, 9, 0, tzinfo=UTC), status="completed")
    world_b = {**world, "patient_id": b.id}
    await _mkapt(db, world_b, start=datetime(2026, 5, 1, 9, 0, tzinfo=UTC), status="completed")
    await _mkapt(db, world_b, start=datetime(2027, 1, 15, 9, 0, tzinfo=UTC))
    world_c = {**world, "patient_id": c.id}
    await _mkapt(db, world_c, start=datetime(2027, 1, 16, 9, 0, tzinfo=UTC))

    a = await db.get(Patient, world["patient_id"])
    assert a is not None
    return world, [a, b, c]


@pytest.mark.asyncio
async def test_last_visit_sort_counts_completed_only(db_session: AsyncSession) -> None:
    world, (a, b, c) = await _world_with_three_patients(db_session)

    patients, total = await PatientService.list_patients(
        db_session, world["clinic_id"], sort="last_visit:desc"
    )
    assert total == 3
    # A (completed May 2) before B (completed May 1, future booking
    # ignored); C never visited → NULLS LAST.
    assert [p.id for p in patients] == [a.id, b.id, c.id]


@pytest.mark.asyncio
async def test_recent_patients_counts_completed_only(db_session: AsyncSession) -> None:
    world, (a, b, c) = await _world_with_three_patients(db_session)

    recent = await PatientService.get_recent_patients(db_session, world["clinic_id"])
    assert [p.id for p, _ in recent] == [a.id, b.id]
    # The date returned is the one the ranking used, newest first.
    assert recent[0][1] > recent[1][1]


@pytest.mark.asyncio
async def test_treatments_and_appointment_ordering(db_session: AsyncSession) -> None:
    from datetime import timedelta

    from app.modules.odontogram.models import Treatment

    world = await _mkworld(db_session)
    other = await _mkworld(db_session)
    people = [await db_session.get(Patient, world["patient_id"])]
    for name in ("B", "C", "D", "E"):
        p = Patient(id=uuid4(), clinic_id=world["clinic_id"], first_name=name, last_name="Test")
        db_session.add(p)
        people.append(p)
    await db_session.commit()
    a, b, c, d, e = people
    base = datetime(2020, 1, 1, tzinfo=UTC)
    await _mkapt(db_session, {**world, "patient_id": a.id}, start=base, status="completed")
    await _mkapt(
        db_session,
        {**world, "patient_id": b.id},
        start=base + timedelta(days=4),
        status="completed",
    )
    await _mkapt(
        db_session,
        {**world, "patient_id": d.id},
        start=base + timedelta(days=2),
        status="completed",
    )

    def treatment(patient, when, **kw):
        return Treatment(
            id=uuid4(),
            clinic_id=kw.pop("clinic_id", world["clinic_id"]),
            patient_id=patient.id,
            clinical_type="cleaning",
            scope="global_mouth",
            status=kw.pop("status", "performed"),
            recorded_at=base,
            performed_at=when,
            **kw,
        )

    db_session.add_all(
        [
            treatment(a, base + timedelta(days=5)),
            treatment(b, base + timedelta(days=1)),
            treatment(c, base + timedelta(days=3)),
            treatment(e, base + timedelta(days=50), status="planned"),
            treatment(e, base + timedelta(days=50), deleted_at=base),
            treatment(e, None),
            treatment(e, datetime.now(UTC) + timedelta(days=365)),
            treatment(e, base + timedelta(days=50), clinic_id=other["clinic_id"]),
        ]
    )
    await db_session.commit()
    desc, total = await PatientService.list_patients(
        db_session, world["clinic_id"], sort="last_visit:desc"
    )
    asc, _ = await PatientService.list_patients(
        db_session, world["clinic_id"], sort="last_visit:asc"
    )
    recent = await PatientService.get_recent_patients(db_session, world["clinic_id"])
    assert total == 5
    assert [p.id for p in desc] == [p.id for p in (a, b, c, d, e)]
    assert [p.id for p in asc] == [p.id for p in (d, c, b, a, e)]
    assert [p.id for p, _ in recent] == [p.id for p in (a, b, c, d)]


@pytest.mark.asyncio
async def test_last_visit_endpoint_permissions_and_clinic_isolation(
    db_session, client, auth_headers
) -> None:
    from app.core.auth.models import ClinicMembership
    from app.modules.odontogram.models import Treatment

    world = await _mkworld(db_session)
    other = await _mkworld(db_session)
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = UUID(me.json()["data"]["user"]["id"])
    membership = ClinicMembership(
        id=uuid4(), user_id=user_id, clinic_id=world["clinic_id"], role="admin"
    )
    db_session.add(membership)
    await db_session.commit()
    url = f"/api/v1/agenda/patients/{world['patient_id']}/last-visit"
    empty = await client.get(url, headers=auth_headers)
    assert empty.status_code == 200, empty.text
    assert empty.json()["data"] is None
    when = datetime(2020, 5, 2, tzinfo=UTC)
    db_session.add(
        Treatment(
            id=uuid4(),
            clinic_id=world["clinic_id"],
            patient_id=world["patient_id"],
            clinical_type="cleaning",
            scope="global_mouth",
            status="performed",
            recorded_at=when,
            performed_at=when,
            performed_by=world["dentist_id"],
        )
    )
    await db_session.commit()
    denied = await client.get(url)
    assert denied.status_code == 401
    response = await client.get(url, headers=auth_headers)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["source"] == "treatment"
    assert response.json()["data"]["professional"]["first_name"] == "Dentist"
    foreign = await client.get(
        f"/api/v1/agenda/patients/{other['patient_id']}/last-visit", headers=auth_headers
    )
    assert foreign.status_code == 404
    await _mkapt(db_session, world, start=datetime(2020, 5, 3, tzinfo=UTC), status="completed")
    response = await client.get(url, headers=auth_headers)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["source"] == "appointment"
    patient = await db_session.get(Patient, world["patient_id"])
    patient.status = "archived"
    await db_session.commit()
    response = await client.get(url, headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["data"]["source"] == "appointment"
    membership.role = "scheduler"
    await db_session.commit()
    response = await client.get(url, headers=auth_headers)
    assert response.status_code == 403
