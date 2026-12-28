"""Tests for bulk family relationships endpoint (B) in patient_relationships."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, Permission, Role, RolePermission, User
from app.core.auth.rbac import invalidate_rbac_cache
from app.core.auth.service import create_access_token, hash_password
from app.database import async_session_maker, get_db
from app.main import app
from app.modules.patient_relationships.models import PatientRelationship
from app.modules.patient_relationships.service import PatientRelationshipsService
from app.modules.patients.models import Patient

FAMILY_REL_URL = "/api/v1/patient_relationships/relationships/family"


async def _make_patient(
    db_session: AsyncSession, clinic_id, first_name: str, last_name: str = "Familia"
) -> Patient:
    p = Patient(id=uuid4(), clinic_id=clinic_id, first_name=first_name, last_name=last_name)
    db_session.add(p)
    await db_session.flush()
    return p


async def _headers_for_permissions(db_session, clinic_id, perm_codes: list[str]) -> dict:
    role_name = f"rel_{uuid4().hex[:8]}"
    role = Role(id=uuid4(), clinic_id=clinic_id, name=role_name, is_system=False)
    db_session.add(role)
    await db_session.flush()
    for code in perm_codes:
        perm = (
            await db_session.execute(select(Permission).where(Permission.code == code))
        ).scalar_one_or_none()
        if perm is None:
            perm = Permission(id=uuid4(), code=code, module=code.split(".")[0])
            db_session.add(perm)
            await db_session.flush()
        db_session.add(RolePermission(role_id=role.id, permission_id=perm.id))
    user = User(
        id=uuid4(),
        email=f"{role_name}@example.test",
        password_hash=hash_password("TestPass123!"),
        first_name="Rel",
        last_name="Tester",
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    db_session.add(
        ClinicMembership(
            id=uuid4(),
            user_id=user.id,
            clinic_id=clinic_id,
            role=role_name,
        )
    )
    await db_session.commit()
    invalidate_rbac_cache()
    token = create_access_token(user.id, token_version=user.token_version)
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_family_four_children_creates_six_sibling_and_four_parent_links_and_is_idempotent(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
):
    parent = await _make_patient(db_session, test_clinic.id, "Elena")
    children = [
        await _make_patient(db_session, test_clinic.id, name)
        for name in ("Hijo1", "Hijo2", "Hijo3", "Hijo4")
    ]
    await db_session.commit()

    payload = {
        "child_ids": [str(c.id) for c in children],
        "parent_patient_id": str(parent.id),
        "link_siblings": True,
        "excluded_sibling_ids": [],
        "notes": {str(children[0].id): "Hermano mayor"},
    }

    res1 = await client.post(FAMILY_REL_URL, json=payload, headers=auth_headers)
    assert res1.status_code == 200, res1.text
    data1 = res1.json()["data"]
    assert data1["created_count"] == 10  # 6 sibling + 4 parent
    assert data1["existing_count"] == 0
    assert data1["rejected_count"] == 0

    # Verify direction: on child's page adult is "parent"; on adult's page child is "child"
    child_rels = await PatientRelationshipsService.list_relationships_for_patient(
        db_session, test_clinic.id, children[0].id
    )
    parent_entry = [r for r in child_rels if r["related_patient_id"] == parent.id]
    assert len(parent_entry) == 1
    assert parent_entry[0]["relationship_type"] == "parent"
    assert parent_entry[0]["notes"] == "Hermano mayor"

    parent_rels = await PatientRelationshipsService.list_relationships_for_patient(
        db_session, test_clinic.id, parent.id
    )
    assert len(parent_rels) == 4
    assert all(r["relationship_type"] == "child" for r in parent_rels)

    # Repeating is idempotent: 0 created, 10 existing
    res2 = await client.post(FAMILY_REL_URL, json=payload, headers=auth_headers)
    assert res2.status_code == 200, res2.text
    data2 = res2.json()["data"]
    assert data2["created_count"] == 0
    assert data2["existing_count"] == 10
    assert data2["rejected_count"] == 0


@pytest.mark.asyncio
async def test_family_existing_reverse_pair_counts_as_existing_not_409(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
):
    parent = await _make_patient(db_session, test_clinic.id, "Padre")
    c1 = await _make_patient(db_session, test_clinic.id, "Uno")
    c2 = await _make_patient(db_session, test_clinic.id, "Dos")
    # Pre-create reverse links: (c2 -> c1 sibling) and (parent -> c1 child)
    db_session.add(
        PatientRelationship(
            clinic_id=test_clinic.id,
            patient_id=c2.id,
            related_patient_id=c1.id,
            relationship_type="sibling",
        )
    )
    db_session.add(
        PatientRelationship(
            clinic_id=test_clinic.id,
            patient_id=parent.id,
            related_patient_id=c1.id,
            relationship_type="child",
        )
    )
    await db_session.commit()

    res = await client.post(
        FAMILY_REL_URL,
        json={
            "child_ids": [str(c1.id), str(c2.id)],
            "parent_patient_id": str(parent.id),
            "link_siblings": True,
        },
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["existing_count"] == 2
    assert data["created_count"] == 1  # only (c2 -> parent) is new
    assert data["rejected_count"] == 0


@pytest.mark.asyncio
async def test_family_excluded_child_gets_no_sibling_links_but_gets_parent_link(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
):
    parent = await _make_patient(db_session, test_clinic.id, "Madre")
    c1 = await _make_patient(db_session, test_clinic.id, "A")
    c2 = await _make_patient(db_session, test_clinic.id, "B")
    c3 = await _make_patient(db_session, test_clinic.id, "C")
    await db_session.commit()

    res = await client.post(
        FAMILY_REL_URL,
        json={
            "child_ids": [str(c1.id), str(c2.id), str(c3.id)],
            "parent_patient_id": str(parent.id),
            "link_siblings": True,
            "excluded_sibling_ids": [str(c3.id)],
        },
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    # Siblings: only (c1, c2) = 1. Parent links: c1, c2, c3 = 3. Total = 4.
    assert data["created_count"] == 4
    c3_rels = await PatientRelationshipsService.list_relationships_for_patient(
        db_session, test_clinic.id, c3.id
    )
    assert len(c3_rels) == 1
    assert c3_rels[0]["related_patient_id"] == parent.id
    assert c3_rels[0]["relationship_type"] == "parent"


@pytest.mark.asyncio
async def test_family_parent_ticked_as_child_is_never_a_sibling(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
):
    mother = await _make_patient(db_session, test_clinic.id, "Madre")
    c1 = await _make_patient(db_session, test_clinic.id, "A")
    c2 = await _make_patient(db_session, test_clinic.id, "B")
    await db_session.commit()

    res = await client.post(
        FAMILY_REL_URL,
        json={
            "child_ids": [str(c1.id), str(c2.id), str(mother.id)],
            "parent_patient_id": str(mother.id),
            "link_siblings": True,
        },
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["rejected_count"] == 1  # the mother as her own parent
    rels = await PatientRelationshipsService.list_relationships_for_patient(
        db_session, test_clinic.id, mother.id
    )
    assert {r["relationship_type"] for r in rels} == {"child"}
    assert {r["related_patient_id"] for r in rels} == {c1.id, c2.id}


@pytest.mark.asyncio
async def test_family_non_patient_parent_is_rejected(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
):
    c1 = await _make_patient(db_session, test_clinic.id, "Nino1")
    c2 = await _make_patient(db_session, test_clinic.id, "Nino2")
    await db_session.commit()

    non_existent_parent = uuid4()
    res = await client.post(
        FAMILY_REL_URL,
        json={
            "child_ids": [str(c1.id), str(c2.id)],
            "parent_patient_id": str(non_existent_parent),
            "link_siblings": False,
        },
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["created_count"] == 0
    assert data["rejected_count"] == 2
    assert all(r["reason"] == "parent_not_found" for r in data["rejected"])


@pytest.mark.asyncio
async def test_family_requires_write_permission(
    client: AsyncClient, db_session: AsyncSession, test_clinic: Clinic
):
    c1 = await _make_patient(db_session, test_clinic.id, "Solo")
    headers = await _headers_for_permissions(
        db_session, test_clinic.id, ["patient_relationships.read"]
    )
    res = await client.post(
        FAMILY_REL_URL,
        json={"child_ids": [str(c1.id)], "link_siblings": True},
        headers=headers,
    )
    assert res.status_code == 403, res.text


async def _own_session_per_request() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_maker() as session:
        yield session


@pytest.mark.asyncio
async def test_family_concurrent_requests_do_not_duplicate(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_clinic: Clinic
):
    parent = await _make_patient(db_session, test_clinic.id, "ConcParent")
    c1 = await _make_patient(db_session, test_clinic.id, "Conc1")
    c2 = await _make_patient(db_session, test_clinic.id, "Conc2")
    c3 = await _make_patient(db_session, test_clinic.id, "Conc3")
    await db_session.commit()

    app.dependency_overrides[get_db] = _own_session_per_request
    try:
        payload_a = {
            "child_ids": [str(c1.id), str(c2.id), str(c3.id)],
            "parent_patient_id": str(parent.id),
            "link_siblings": True,
        }
        payload_b = {
            "child_ids": [str(c3.id), str(c2.id), str(c1.id)],
            "parent_patient_id": str(parent.id),
            "link_siblings": True,
        }

        async def call(body: dict):
            return await client.post(FAMILY_REL_URL, json=body, headers=auth_headers)

        r1, r2 = await asyncio.gather(call(payload_a), call(payload_b))
        assert r1.status_code == 200, r1.text
        assert r2.status_code == 200, r2.text
        total_created = r1.json()["data"]["created_count"] + r2.json()["data"]["created_count"]
        assert total_created == 6  # 3 sibling + 3 parent
    finally:
        app.dependency_overrides.pop(get_db, None)

    async with async_session_maker() as fresh:
        count = await fresh.scalar(
            select(func.count())
            .select_from(PatientRelationship)
            .where(PatientRelationship.clinic_id == test_clinic.id)
        )
    assert count == 6
