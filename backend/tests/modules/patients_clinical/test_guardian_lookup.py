"""Tests for legal guardian lookup endpoints in patients_clinical (FC)."""

from __future__ import annotations

from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.auth.models import Clinic, ClinicMembership, Permission, Role, RolePermission, User
from app.core.auth.rbac import invalidate_rbac_cache
from app.core.auth.service import create_access_token, hash_password
from app.core.patient_access import PatientAccessLog
from app.modules.patients.models import Patient
from app.modules.patients_clinical.service import PatientsClinicalService

BASE = "/api/v1/patients_clinical/legal-guardian-candidates"


async def _make_patient(
    db_session,
    clinic_id,
    *,
    first_name: str,
    last_name: str,
    phone: str | None = None,
    national_id: str | None = None,
    email: str | None = None,
    address: dict | None = None,
    status: str = "active",
) -> Patient:
    p = Patient(
        id=uuid4(),
        clinic_id=clinic_id,
        first_name=first_name,
        last_name=last_name,
        phone=phone,
        national_id=national_id,
        email=email,
        address=address,
        status=status,
    )
    db_session.add(p)
    await db_session.flush()
    return p


async def _headers_for_permissions(db_session, clinic_id, perm_codes: list[str]) -> dict:
    role_name = f"custom_{uuid4().hex[:8]}"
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
        first_name="Test",
        last_name="Role",
        is_active=True,
    )
    db_session.add(user)
    await db_session.flush()
    membership = ClinicMembership(
        id=uuid4(),
        user_id=user.id,
        clinic_id=clinic_id,
        role=role_name,
    )
    db_session.add(membership)
    await db_session.commit()
    invalidate_rbac_cache()
    token = create_access_token(user.id, token_version=user.token_version)
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_search_requires_both_permissions(client: AsyncClient, db_session, test_clinic):
    """Both patients_clinical.emergency.read and patients.read are required."""
    only_emergency = await _headers_for_permissions(
        db_session, test_clinic.id, ["patients_clinical.emergency.read"]
    )
    only_patients = await _headers_for_permissions(db_session, test_clinic.id, ["patients.read"])
    neither = await _headers_for_permissions(db_session, test_clinic.id, [])

    for headers in (only_emergency, only_patients, neither):
        res = await client.get(BASE, params={"q": "Ana"}, headers=headers)
        assert res.status_code == 403, res.text
        detail = await client.get(f"{BASE}/patient/{uuid4()}", headers=headers)
        assert detail.status_code == 403, detail.text


@pytest.mark.asyncio
async def test_search_query_min_length_and_limit(
    client: AsyncClient, auth_headers: dict, db_session, test_clinic
):
    """Query requires at least 2 non-whitespace characters and caps at 10 results."""
    res_short = await client.get(BASE, params={"q": "a"}, headers=auth_headers)
    assert res_short.status_code == 422
    res_spaces = await client.get(BASE, params={"q": " a "}, headers=auth_headers)
    assert res_spaces.status_code == 422

    for i in range(12):
        await _make_patient(
            db_session,
            test_clinic.id,
            first_name=f"TutorCap{i:02d}",
            last_name="Prueba",
            phone=f"+34600111{i:03d}",
            national_id=f"100000{i:02d}A",
        )
    await db_session.commit()

    res = await client.get(BASE, params={"q": "TutorCap"}, headers=auth_headers)
    assert res.status_code == 200, res.text
    assert len(res.json()["data"]) == 10


@pytest.mark.asyncio
async def test_search_clinic_isolation(
    client: AsyncClient, auth_headers: dict, db_session, test_clinic
):
    """Another clinic's patients and guardians are never returned."""
    other_clinic = Clinic(id=uuid4(), name="Other Clinic", tax_id="B99999999")
    db_session.add(other_clinic)
    await db_session.flush()

    other_patient = await _make_patient(
        db_session,
        other_clinic.id,
        first_name="Silvia",
        last_name="Ajena",
        phone="+34699888777",
        national_id="99887766Z",
    )
    await PatientsClinicalService.upsert_legal_guardian(
        db_session,
        other_clinic.id,
        other_patient.id,
        {
            "name": "Roberto Ajeno",
            "relationship": "parent",
            "dni": "88776655X",
            "phone": "+34699111222",
            "email": "roberto@example.test",
            "address": "Calle Otra 1",
        },
    )
    await db_session.commit()

    res_p = await client.get(BASE, params={"q": "Ajena"}, headers=auth_headers)
    assert res_p.status_code == 200
    assert res_p.json()["data"] == []

    res_g = await client.get(BASE, params={"q": "Ajeno"}, headers=auth_headers)
    assert res_g.status_code == 200
    assert res_g.json()["data"] == []

    det_p = await client.get(f"{BASE}/patient/{other_patient.id}", headers=auth_headers)
    assert det_p.status_code == 404
    det_g = await client.get(f"{BASE}/guardian/{other_patient.id}", headers=auth_headers)
    assert det_g.status_code == 404


@pytest.mark.asyncio
async def test_search_masks_dni_and_detail_returns_full_and_logs_access(
    client: AsyncClient, auth_headers: dict, db_session, test_clinic
):
    """List masks DNI; detail returns full fields and records PatientAccessLog."""
    parent = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Lucía",
        last_name="Mendoza",
        phone="+34 612 345 678",
        national_id="12345678A",
        email="lucia.mendoza@example.test",
        address={"street": "Calle Sol 12", "postal_code": "28010", "city": "Madrid"},
    )
    await db_session.commit()

    # Search by accent-insensitive reversed name, phone digits, and DNI
    for q in ("mendoza lucia", "612345678", "12345678a"):
        res = await client.get(BASE, params={"q": q}, headers=auth_headers)
        assert res.status_code == 200, res.text
        items = res.json()["data"]
        assert len(items) == 1
        item = items[0]
        assert item["source"] == "patient"
        assert item["source_id"] == str(parent.id)
        assert item["name"] == "Lucía Mendoza"
        assert "dni" not in item
        assert item["dni_masked"] is not None
        assert "12345678A" not in item["dni_masked"]
        assert item["dni_masked"].endswith("678A")

    # Fetch full details on select
    det = await client.get(f"{BASE}/patient/{parent.id}", headers=auth_headers)
    assert det.status_code == 200, det.text
    data = det.json()["data"]
    assert data["name"] == "Lucía Mendoza"
    assert data["dni"] == "12345678A"
    assert data["phone"] == "+34 612 345 678"
    assert data["email"] == "lucia.mendoza@example.test"
    assert "Calle Sol 12" in (data["address"] or "")
    assert "Madrid" in (data["address"] or "")

    # Access log recorded as patient_record for source == "patient"
    logs = (
        (
            await db_session.execute(
                select(PatientAccessLog).where(
                    PatientAccessLog.clinic_id == test_clinic.id,
                    PatientAccessLog.patient_id == parent.id,
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(logs) == 1
    assert logs[0].resource == "patient_record"


@pytest.mark.asyncio
async def test_deduplication_prefers_patient_and_excludes_archived_and_self(
    client: AsyncClient, auth_headers: dict, db_session, test_clinic
):
    """Deduplicates patient+guardian by normalized DNI or name+phone, excludes archived and self."""
    # Patient who is ALSO written as guardian on child1 (same normalized DNI with dash/lowercase)
    parent_by_dni = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Carlos",
        last_name="Navarro",
        phone="+34611222333",
        national_id="44556677K",
        email="carlos.paciente@example.test",
    )
    child1 = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Mateo",
        last_name="Navarro",
        phone="+34611222333",
    )
    await PatientsClinicalService.upsert_legal_guardian(
        db_session,
        test_clinic.id,
        child1.id,
        {
            "name": "Carlos Navarro",
            "relationship": "parent",
            "dni": "44556677-k",
            "phone": "600000000",
            "email": "carlos.tutor@example.test",
        },
    )

    # Patient who is ALSO written as guardian on child2 (no DNI, same name + phone)
    parent_by_phone = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Elena",
        last_name="Ríos",
        phone="+34 655 444 333",
        email="elena.paciente@example.test",
    )
    child2 = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Hugo",
        last_name="Ríos",
    )
    await PatientsClinicalService.upsert_legal_guardian(
        db_session,
        test_clinic.id,
        child2.id,
        {
            "name": "Elena Rios",
            "relationship": "parent",
            "dni": None,
            "phone": "655444333",
            "email": "elena.tutor@example.test",
        },
    )

    # Standalone guardian (not a patient) on child1's sibling
    child3 = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Nora",
        last_name="Serrano",
    )
    await PatientsClinicalService.upsert_legal_guardian(
        db_session,
        test_clinic.id,
        child3.id,
        {
            "name": "Marta Serrano",
            "relationship": "parent",
            "dni": "77889900M",
            "phone": "+34677889900",
            "email": "marta@example.test",
            "address": "Avda Norte 5",
        },
    )

    # Archived patient + archived guardian should be ignored
    archived_patient = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Archivado",
        last_name="Navarro",
        phone="+34699000111",
        national_id="11112222B",
        status="archived",
    )
    child_archived_g = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Leo",
        last_name="Navarro",
    )
    g_row = await PatientsClinicalService.upsert_legal_guardian(
        db_session,
        test_clinic.id,
        child_archived_g.id,
        {
            "name": "Borrado Navarro",
            "relationship": "parent",
            "dni": "33334444C",
            "phone": "+34688000111",
        },
    )
    await PatientsClinicalService.delete_legal_guardian(db_session, g_row)
    await db_session.commit()

    # 1. Deduplication by DNI -> single patient row, excludes child1 when exclude_patient_id=child1.id, excludes archived
    res_dni = await client.get(
        BASE,
        params={"q": "Navarro", "exclude_patient_id": str(child1.id)},
        headers=auth_headers,
    )
    assert res_dni.status_code == 200
    items_dni = res_dni.json()["data"]
    names_dni = [i["name"] for i in items_dni]
    assert "Carlos Navarro" in names_dni
    assert names_dni.count("Carlos Navarro") == 1
    carlos = next(i for i in items_dni if i["name"] == "Carlos Navarro")
    assert carlos["source"] == "patient"
    assert carlos["source_id"] == str(parent_by_dni.id)
    assert "Mateo Navarro" not in names_dni  # excluded self
    assert "Archivado Navarro" not in names_dni  # archived patient ignored
    assert "Borrado Navarro" not in names_dni  # archived guardian ignored

    # Archived patient detail returns 404
    det_arch = await client.get(f"{BASE}/patient/{archived_patient.id}", headers=auth_headers)
    assert det_arch.status_code == 404

    # 2. Deduplication by name + phone -> single patient row
    res_phone = await client.get(
        BASE,
        params={"q": "Elena", "exclude_patient_id": str(child2.id)},
        headers=auth_headers,
    )
    assert res_phone.status_code == 200
    items_phone = res_phone.json()["data"]
    assert len(items_phone) == 1
    assert items_phone[0]["source"] == "patient"
    assert items_phone[0]["source_id"] == str(parent_by_phone.id)

    # 3. Standalone guardian source works for search + detail
    res_g = await client.get(BASE, params={"q": "Marta Serrano"}, headers=auth_headers)
    assert res_g.status_code == 200
    items_g = res_g.json()["data"]
    assert len(items_g) == 1
    assert items_g[0]["source"] == "guardian"
    assert items_g[0]["source_id"] == str(child3.id)
    assert items_g[0]["dni_masked"] == "*****900M"

    det_g = await client.get(f"{BASE}/guardian/{child3.id}", headers=auth_headers)
    assert det_g.status_code == 200
    assert det_g.json()["data"]["dni"] == "77889900M"
    assert det_g.json()["data"]["address"] == "Avda Norte 5"

    # Access log recorded as medical_history for source == "guardian"
    guardian_logs = (
        (
            await db_session.execute(
                select(PatientAccessLog).where(
                    PatientAccessLog.clinic_id == test_clinic.id,
                    PatientAccessLog.patient_id == child3.id,
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(guardian_logs) == 1
    assert guardian_logs[0].resource == "medical_history"
