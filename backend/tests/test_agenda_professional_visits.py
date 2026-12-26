"""Tests for informative professional visit days in the agenda module."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.service import create_access_token, hash_password
from app.modules.agenda.models import Appointment
from app.modules.agenda.visit_service import (
    InvalidVisitRangeError,
    ProfessionalNotFoundError,
    ProfessionalVisitService,
)

BASE = "/api/v1/agenda/professional-visits"
APPOINTMENT_DAYS = "/api/v1/agenda/professional-appointment-days"


def _auth_for(user: User, clinic: Clinic) -> dict[str, str]:
    token = create_access_token(user.id, token_version=user.token_version)
    return {
        "Authorization": f"Bearer {token}",
        "X-Clinic-ID": str(clinic.id),
    }


@pytest_asyncio.fixture
async def visit_world(db_session: AsyncSession):
    clinic_a = Clinic(
        id=uuid4(),
        name="Clínica Demo A",
        tax_id="B00000001",
        address={"city": "Madrid"},
        settings={},
    )
    clinic_b = Clinic(
        id=uuid4(),
        name="Clínica Demo B",
        tax_id="B00000002",
        address={"city": "Valencia"},
        settings={},
    )
    db_session.add_all([clinic_a, clinic_b])
    await db_session.flush()

    def _mk_user(prefix: str, first: str, last: str, active: bool = True) -> User:
        return User(
            id=uuid4(),
            email=f"{prefix}-{uuid4().hex[:8]}@demo.clinic",
            password_hash=hash_password("TestPass1234"),
            first_name=first,
            last_name=last,
            is_active=active,
        )

    admin_a = _mk_user("admin-a", "Admin", "Demo")
    assistant_a = _mk_user("asst-a", "Reception", "Assistant")
    specialist_1 = _mk_user("spec-1", "Dra. Clara", "Vega")
    specialist_2 = _mk_user("spec-2", "Dr. Mateo", "Ríos")
    non_prof = _mk_user("nonprof", "Staff", "Only")
    viewer_a = _mk_user("viewer-a", "Limited", "User")
    admin_b = _mk_user("admin-b", "Admin", "Other")
    specialist_b = _mk_user("spec-b", "Dra. Nora", "Sol")

    db_session.add_all(
        [
            admin_a,
            assistant_a,
            specialist_1,
            specialist_2,
            non_prof,
            viewer_a,
            admin_b,
            specialist_b,
        ]
    )
    await db_session.flush()

    db_session.add_all(
        [
            ClinicMembership(
                id=uuid4(),
                user_id=admin_a.id,
                clinic_id=clinic_a.id,
                role="admin",
                is_professional=False,
            ),
            ClinicMembership(
                id=uuid4(),
                user_id=assistant_a.id,
                clinic_id=clinic_a.id,
                role="assistant",
                is_professional=False,
            ),
            ClinicMembership(
                id=uuid4(),
                user_id=specialist_1.id,
                clinic_id=clinic_a.id,
                role="dentist",
                is_professional=True,
            ),
            ClinicMembership(
                id=uuid4(),
                user_id=specialist_2.id,
                clinic_id=clinic_a.id,
                role="dentist",
                is_professional=True,
            ),
            ClinicMembership(
                id=uuid4(),
                user_id=non_prof.id,
                clinic_id=clinic_a.id,
                role="receptionist",
                is_professional=False,
            ),
            ClinicMembership(
                id=uuid4(),
                user_id=viewer_a.id,
                clinic_id=clinic_a.id,
                role="guest",
                is_professional=False,
            ),
            ClinicMembership(
                id=uuid4(),
                user_id=admin_b.id,
                clinic_id=clinic_b.id,
                role="admin",
                is_professional=False,
            ),
            ClinicMembership(
                id=uuid4(),
                user_id=specialist_b.id,
                clinic_id=clinic_b.id,
                role="dentist",
                is_professional=True,
            ),
        ]
    )
    await db_session.commit()

    return {
        "clinic_a": clinic_a,
        "clinic_b": clinic_b,
        "admin_a": admin_a,
        "assistant_a": assistant_a,
        "specialist_1": specialist_1,
        "specialist_2": specialist_2,
        "non_prof": non_prof,
        "viewer_a": viewer_a,
        "admin_b": admin_b,
        "specialist_b": specialist_b,
        "headers_admin_a": _auth_for(admin_a, clinic_a),
        "headers_assistant_a": _auth_for(assistant_a, clinic_a),
        "headers_viewer_a": _auth_for(viewer_a, clinic_a),
        "headers_admin_b": _auth_for(admin_b, clinic_b),
    }


@pytest.mark.asyncio
async def test_batch_add_idempotent_duplicate_dates_and_remove(
    client: AsyncClient, visit_world: dict
):
    headers = visit_world["headers_assistant_a"]
    spec_id = str(visit_world["specialist_1"].id)

    # First batch add with duplicate date in payload
    resp = await client.put(
        BASE,
        headers=headers,
        json={
            "user_id": spec_id,
            "add_dates": ["2026-05-04", "2026-05-11", "2026-05-11", "2026-05-18"],
            "remove_dates": [],
            "start_time": "09:30",
            "end_time": "14:00",
            "note": "  Ortodoncia mañana  ",
        },
    )
    assert resp.status_code == 200, resp.text
    rows = resp.json()["data"]
    assert [r["visit_date"] for r in rows] == ["2026-05-04", "2026-05-11", "2026-05-18"]
    assert all(r["start_time"].startswith("09:30") for r in rows)
    assert all(r["end_time"].startswith("14:00") for r in rows)
    assert all(r["note"] == "Ortodoncia mañana" for r in rows)

    # Idempotent re-upsert updates metadata and removes one date + a non-existent date
    resp2 = await client.put(
        BASE,
        headers=headers,
        json={
            "user_id": spec_id,
            "add_dates": ["2026-05-04", "2026-05-25"],
            "remove_dates": ["2026-05-11", "2026-05-29"],
            "start_time": None,
            "end_time": None,
            "note": "   ",
        },
    )
    assert resp2.status_code == 200, resp2.text
    rows2 = resp2.json()["data"]
    assert [r["visit_date"] for r in rows2] == ["2026-05-04", "2026-05-25"]
    assert all(r["start_time"] is None and r["end_time"] is None for r in rows2)
    assert all(r["note"] is None for r in rows2)

    # List month range
    listed = await client.get(
        BASE,
        headers=headers,
        params={"start": "2026-05-01", "end": "2026-05-31"},
    )
    assert listed.status_code == 200
    assert [r["visit_date"] for r in listed.json()["data"]] == [
        "2026-05-04",
        "2026-05-18",
        "2026-05-25",
    ]

    # Delete a single visit by id
    visit_id = listed.json()["data"][0]["id"]
    del_resp = await client.delete(f"{BASE}/{visit_id}", headers=headers)
    assert del_resp.status_code == 204

    # Deleting again returns 404
    del_again = await client.delete(f"{BASE}/{visit_id}", headers=headers)
    assert del_again.status_code == 404


@pytest.mark.asyncio
async def test_range_filter_and_professional_filter(client: AsyncClient, visit_world: dict):
    headers = visit_world["headers_admin_a"]
    s1 = str(visit_world["specialist_1"].id)
    s2 = str(visit_world["specialist_2"].id)

    await client.put(
        BASE,
        headers=headers,
        json={"user_id": s1, "add_dates": ["2026-06-02", "2026-06-16"]},
    )
    await client.put(
        BASE,
        headers=headers,
        json={"user_id": s2, "add_dates": ["2026-06-09", "2026-06-16"]},
    )

    # Sub-range only returns June 8-20
    r_range = await client.get(
        BASE,
        headers=headers,
        params={"start": "2026-06-08", "end": "2026-06-20"},
    )
    assert r_range.status_code == 200
    assert [(x["visit_date"], x["user_id"]) for x in r_range.json()["data"]] == [
        ("2026-06-09", s2),
        ("2026-06-16", s1),
        ("2026-06-16", s2),
    ]

    # Filter by professional_id
    r_prof = await client.get(
        BASE,
        headers=headers,
        params={"start": "2026-06-01", "end": "2026-06-30", "professional_id": s1},
    )
    assert r_prof.status_code == 200
    assert [x["visit_date"] for x in r_prof.json()["data"]] == ["2026-06-02", "2026-06-16"]

    # Invalid range (end < start) -> 400
    r_bad = await client.get(
        BASE,
        headers=headers,
        params={"start": "2026-06-20", "end": "2026-06-10"},
    )
    assert r_bad.status_code == 400


@pytest.mark.asyncio
async def test_multitenancy_isolation(client: AsyncClient, visit_world: dict):
    headers_a = visit_world["headers_admin_a"]
    headers_b = visit_world["headers_admin_b"]
    s1 = str(visit_world["specialist_1"].id)

    created = await client.put(
        BASE,
        headers=headers_a,
        json={"user_id": s1, "add_dates": ["2026-07-03"]},
    )
    assert created.status_code == 200
    visit_id = created.json()["data"][0]["id"]

    # Clinic B sees nothing
    listed_b = await client.get(
        BASE,
        headers=headers_b,
        params={"start": "2026-07-01", "end": "2026-07-31"},
    )
    assert listed_b.status_code == 200
    assert listed_b.json()["data"] == []

    # Clinic B cannot write for Clinic A's professional -> 404
    write_b = await client.put(
        BASE,
        headers=headers_b,
        json={"user_id": s1, "add_dates": ["2026-07-10"]},
    )
    assert write_b.status_code == 404

    # Clinic B cannot delete Clinic A's visit -> 404
    del_b = await client.delete(f"{BASE}/{visit_id}", headers=headers_b)
    assert del_b.status_code == 404

    # Visit still exists in Clinic A
    listed_a = await client.get(
        BASE,
        headers=headers_a,
        params={"start": "2026-07-01", "end": "2026-07-31"},
    )
    assert len(listed_a.json()["data"]) == 1


@pytest.mark.asyncio
async def test_permissions_and_validation_errors(client: AsyncClient, visit_world: dict):
    headers_viewer = visit_world["headers_viewer_a"]
    headers_admin = visit_world["headers_admin_a"]
    s1 = str(visit_world["specialist_1"].id)

    # Role without agenda.appointments.{read,write} gets 403
    r_get = await client.get(
        BASE,
        headers=headers_viewer,
        params={"start": "2026-08-01", "end": "2026-08-31"},
    )
    assert r_get.status_code == 403

    r_put = await client.put(
        BASE,
        headers=headers_viewer,
        json={"user_id": s1, "add_dates": ["2026-08-05"]},
    )
    assert r_put.status_code == 403

    r_del = await client.delete(f"{BASE}/{uuid4()}", headers=headers_viewer)
    assert r_del.status_code == 403

    # Unknown professional -> 404
    r_missing = await client.put(
        BASE,
        headers=headers_admin,
        json={"user_id": str(uuid4()), "add_dates": ["2026-08-05"]},
    )
    assert r_missing.status_code == 404

    # Non-professional clinic member -> 404
    r_nonprof = await client.put(
        BASE,
        headers=headers_admin,
        json={"user_id": str(visit_world["non_prof"].id), "add_dates": ["2026-08-05"]},
    )
    assert r_nonprof.status_code == 404

    # Invalid time range -> 422
    r_bad_time = await client.put(
        BASE,
        headers=headers_admin,
        json={
            "user_id": s1,
            "add_dates": ["2026-08-05"],
            "start_time": "14:00",
            "end_time": "10:00",
        },
    )
    assert r_bad_time.status_code == 422

    # Overlapping add_dates and remove_dates -> 422
    r_overlap = await client.put(
        BASE,
        headers=headers_admin,
        json={
            "user_id": s1,
            "add_dates": ["2026-08-05"],
            "remove_dates": ["2026-08-05"],
        },
    )
    assert r_overlap.status_code == 422


@pytest.mark.asyncio
async def test_service_layer_direct(db_session: AsyncSession, visit_world: dict):
    clinic_a = visit_world["clinic_a"]
    spec = visit_world["specialist_1"]

    with pytest.raises(InvalidVisitRangeError):
        await ProfessionalVisitService.list_visits(
            db_session, clinic_a.id, start=date(2026, 9, 10), end=date(2026, 9, 1)
        )

    with pytest.raises(ProfessionalNotFoundError):
        await ProfessionalVisitService.batch_update(
            db_session, clinic_a.id, uuid4(), add_dates=[date(2026, 9, 5)], remove_dates=[]
        )

    saved = await ProfessionalVisitService.batch_update(
        db_session,
        clinic_a.id,
        spec.id,
        add_dates=[date(2026, 9, 5)],
        remove_dates=[],
        start_time=time(10, 0),
        end_time=time(13, 30),
        note="Implantología",
    )
    await db_session.commit()
    assert len(saved) == 1
    assert saved[0].visit_date == date(2026, 9, 5)


@pytest.mark.asyncio
async def test_appointment_days_count_local_dates_and_isolate_clinics(
    client: AsyncClient, db_session: AsyncSession, visit_world: dict
):
    clinic_a = visit_world["clinic_a"]
    clinic_b = visit_world["clinic_b"]
    clinic_a.timezone = "America/New_York"
    clinic_b.timezone = "Europe/Madrid"
    professional = visit_world["specialist_1"]
    other = visit_world["specialist_2"]
    db_session.add(
        ClinicMembership(
            clinic_id=clinic_b.id, user_id=professional.id, role="dentist", is_professional=True
        )
    )
    late = datetime(2026, 5, 4, 23, 30, tzinfo=ZoneInfo(clinic_a.timezone))
    rows = [
        (clinic_a.id, professional.id, late.replace(hour=0, minute=0), "scheduled"),
        (clinic_a.id, professional.id, late, "confirmed"),
        (clinic_a.id, professional.id, late.replace(hour=21), "cancelled"),
        (clinic_a.id, professional.id, late.replace(day=5, hour=0, minute=0), "scheduled"),
        (clinic_a.id, other.id, late, "completed"),
        (clinic_b.id, professional.id, late, "scheduled"),
    ]
    db_session.add_all(
        [
            Appointment(
                clinic_id=clinic_id,
                professional_id=professional_id,
                start_time=start,
                end_time=start + timedelta(minutes=45),
                status=status,
                treatment_type="Motivo sintético",
            )
            for clinic_id, professional_id, start, status in rows
        ]
    )
    await db_session.commit()

    params = {"start": "2026-05-04", "end": "2026-05-04"}
    headers = visit_world["headers_assistant_a"]
    response = await client.get(APPOINTMENT_DAYS, params=params, headers=headers)
    assert response.status_code == 200
    own_day = {"professional_id": str(professional.id), "date": "2026-05-04", "count": 2}
    other_day = {"professional_id": str(other.id), "date": "2026-05-04", "count": 1}
    assert sorted(response.json()["data"], key=lambda row: row["count"]) == [other_day, own_day]

    params["professional_id"] = str(professional.id)
    response = await client.get(APPOINTMENT_DAYS, params=params, headers=headers)
    assert response.status_code == 200
    assert response.json()["data"] == [own_day]

    headers_b = visit_world["headers_admin_b"]
    response = await client.get(APPOINTMENT_DAYS, params=params, headers=headers_b)
    assert response.status_code == 200
    assert response.json()["data"] == []
    params.update(start="2026-05-05", end="2026-05-05")
    response = await client.get(APPOINTMENT_DAYS, params=params, headers=headers_b)
    assert response.status_code == 200
    assert response.json()["data"] == [{**own_day, "date": "2026-05-05", "count": 1}]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("end", "expected"), [("2026-03-03", 200), ("2026-03-04", 400), ("2025-12-31", 400)]
)
async def test_appointment_days_range(client: AsyncClient, visit_world: dict, end, expected):
    response = await client.get(
        APPOINTMENT_DAYS,
        params={"start": "2026-01-01", "end": end},
        headers=visit_world["headers_admin_a"],
    )
    assert response.status_code == expected


@pytest.mark.asyncio
async def test_appointment_days_requires_read_permission(client: AsyncClient, visit_world: dict):
    response = await client.get(
        APPOINTMENT_DAYS,
        params={"start": "2026-05-01", "end": "2026-05-31"},
        headers=visit_world["headers_viewer_a"],
    )
    assert response.status_code == 403
