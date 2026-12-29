"""Tests for family legal-guardian bulk apply (A) and derived family lookup (C0) in patients_clinical."""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.auth.models import Clinic, ClinicMembership, Permission, Role, RolePermission, User
from app.core.auth.rbac import invalidate_rbac_cache
from app.core.auth.service import create_access_token, hash_password
from app.core.patient_access import PatientAccessLog
from app.modules.patients.models import Patient
from app.modules.patients_clinical.models import LegalGuardian
from app.modules.patients_clinical.service import PatientsClinicalService

APPLY_URL = "/api/v1/patients_clinical/legal-guardians/apply"
FAMILY_URL = "/api/v1/patients_clinical/patients/{patient_id}/family"


async def _make_patient(
    db_session,
    clinic_id,
    *,
    first_name: str,
    last_name: str,
    phone: str | None = None,
    secondary_phones: list[dict] | None = None,
    national_id: str | None = None,
    email: str | None = None,
    address: dict | None = None,
    date_of_birth: date | None = None,
    status: str = "active",
) -> Patient:
    p = Patient(
        id=uuid4(),
        clinic_id=clinic_id,
        first_name=first_name,
        last_name=last_name,
        phone=phone,
        secondary_phones=secondary_phones,
        national_id=national_id,
        email=email,
        address=address,
        date_of_birth=date_of_birth,
        status=status,
    )
    db_session.add(p)
    await db_session.flush()
    return p


async def _headers_for_permissions(db_session, clinic_id, perm_codes: list[str]) -> dict:
    role_name = f"fam_{uuid4().hex[:8]}"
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
        first_name="Family",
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


# --- Endpoint A: POST /legal-guardians/apply -----------------------------


@pytest.mark.asyncio
async def test_apply_guardian_to_three_patients_and_idempotency(
    client: AsyncClient, auth_headers: dict, db_session, test_clinic: Clinic
):
    c1 = await _make_patient(db_session, test_clinic.id, first_name="Lucia", last_name="Vega")
    c2 = await _make_patient(db_session, test_clinic.id, first_name="Mateo", last_name="Vega")
    c3 = await _make_patient(db_session, test_clinic.id, first_name="Sofia", last_name="Vega")
    await db_session.commit()

    payload = {
        "name": "Elena Vega Ruiz",
        "relationship": "parent",
        "dni": "12345678Z",
        "phone": "+34 600 111 222",
        "email": "elena.vega@example.com",
        "address": "Calle Sol 12, Madrid",
        "patient_ids": [str(c1.id), str(c2.id), str(c3.id)],
    }

    res1 = await client.post(APPLY_URL, json=payload, headers=auth_headers)
    assert res1.status_code == 200, res1.text
    body1 = res1.json()["data"]
    assert body1["applied_count"] == 3
    assert body1["same_count"] == 0
    assert body1["skipped_count"] == 0
    assert body1["not_found_count"] == 0
    assert [r["status"] for r in body1["results"]] == ["applied", "applied", "applied"]

    # Second identical execution is idempotent and changes nothing
    res2 = await client.post(APPLY_URL, json=payload, headers=auth_headers)
    assert res2.status_code == 200, res2.text
    body2 = res2.json()["data"]
    assert body2["applied_count"] == 0
    assert body2["same_count"] == 3
    assert [r["status"] for r in body2["results"]] == ["same", "same", "same"]


@pytest.mark.asyncio
async def test_apply_guardian_skips_patient_with_other_guardian_never_overwrites(
    client: AsyncClient, auth_headers: dict, db_session, test_clinic: Clinic
):
    c1 = await _make_patient(db_session, test_clinic.id, first_name="Leo", last_name="Nunez")
    c2 = await _make_patient(db_session, test_clinic.id, first_name="Noa", last_name="Nunez")
    await PatientsClinicalService.upsert_legal_guardian(
        db_session,
        test_clinic.id,
        c2.id,
        {
            "name": "Carlos Nunez",
            "relationship": "parent",
            "dni": "99887766X",
            "phone": "+34 611 999 888",
        },
    )
    await db_session.commit()

    payload = {
        "name": "Marta Gil",
        "relationship": "parent",
        "dni": "11223344A",
        "phone": "+34 600 222 333",
        "patient_ids": [str(c1.id), str(c2.id)],
    }
    res = await client.post(APPLY_URL, json=payload, headers=auth_headers)
    assert res.status_code == 200, res.text
    body = res.json()["data"]
    assert body["applied_count"] == 1
    assert body["skipped_count"] == 1
    by_id = {r["patient_id"]: r for r in body["results"]}
    assert by_id[str(c1.id)]["status"] == "applied"
    assert by_id[str(c2.id)]["status"] == "has_other"
    assert by_id[str(c2.id)]["existing_guardian_name"] == "Carlos Nunez"

    # Verify c2's existing guardian was not overwritten
    clinic_id = test_clinic.id
    c2_id = c2.id
    db_session.expire_all()
    g2 = await PatientsClinicalService.get_legal_guardian(db_session, clinic_id, c2_id)
    assert g2 is not None
    assert g2.name == "Carlos Nunez"
    assert g2.dni == "99887766X"


@pytest.mark.asyncio
async def test_apply_guardian_other_clinic_returns_not_found(
    client: AsyncClient, auth_headers: dict, db_session, test_clinic: Clinic
):
    other_clinic = Clinic(id=uuid4(), name="Other Clinic", tax_id="B99999991")
    db_session.add(other_clinic)
    await db_session.flush()
    other_patient = await _make_patient(
        db_session, other_clinic.id, first_name="Ajeno", last_name="Clinica"
    )
    own_patient = await _make_patient(
        db_session, test_clinic.id, first_name="Propio", last_name="Clinica"
    )
    await db_session.commit()

    payload = {
        "name": "Laura Perez",
        "relationship": "parent",
        "dni": "44556677B",
        "phone": "+34 600 444 555",
        "patient_ids": [str(own_patient.id), str(other_patient.id)],
    }
    res = await client.post(APPLY_URL, json=payload, headers=auth_headers)
    assert res.status_code == 200, res.text
    by_id = {r["patient_id"]: r for r in res.json()["data"]["results"]}
    assert by_id[str(own_patient.id)]["status"] == "applied"
    assert by_id[str(other_patient.id)]["status"] == "not_found"

    # Ensure other clinic patient has no guardian created
    other_g = await PatientsClinicalService.get_legal_guardian(
        db_session, other_clinic.id, other_patient.id
    )
    assert other_g is None


@pytest.mark.asyncio
async def test_apply_guardian_requires_emergency_write_permission(
    client: AsyncClient, db_session, test_clinic: Clinic
):
    c1 = await _make_patient(db_session, test_clinic.id, first_name="Hugo", last_name="Sanz")
    headers_readonly = await _headers_for_permissions(
        db_session, test_clinic.id, ["patients_clinical.emergency.read", "patients.read"]
    )
    res = await client.post(
        APPLY_URL,
        json={
            "name": "Rosa Sanz",
            "relationship": "parent",
            "phone": "+34 600 123 123",
            "patient_ids": [str(c1.id)],
        },
        headers=headers_readonly,
    )
    assert res.status_code == 403, res.text


@pytest.mark.asyncio
async def test_apply_guardian_revives_archived_guardian(
    client: AsyncClient, auth_headers: dict, db_session, test_clinic: Clinic
):
    c1 = await _make_patient(db_session, test_clinic.id, first_name="Ines", last_name="Mora")
    old_g = await PatientsClinicalService.upsert_legal_guardian(
        db_session,
        test_clinic.id,
        c1.id,
        {
            "name": "Tutor Antiguo",
            "relationship": "other",
            "dni": "00000001A",
            "phone": "+34 600 000 001",
        },
    )
    await PatientsClinicalService.delete_legal_guardian(db_session, old_g)
    await db_session.commit()

    res = await client.post(
        APPLY_URL,
        json={
            "name": "Ana Mora",
            "relationship": "parent",
            "dni": "22334455C",
            "phone": "+34 600 777 888",
            "patient_ids": [str(c1.id)],
        },
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    assert res.json()["data"]["results"][0]["status"] == "applied"

    c1_id = c1.id
    db_session.expire_all()
    row = (
        await db_session.execute(select(LegalGuardian).where(LegalGuardian.patient_id == c1_id))
    ).scalar_one()
    assert row.status == "active"
    assert row.name == "Ana Mora"
    assert row.dni == "22334455C"


@pytest.mark.asyncio
async def test_apply_guardian_rejects_more_than_10_patients(
    client: AsyncClient, auth_headers: dict, test_clinic: Clinic
):
    assert test_clinic.id is not None
    res = await client.post(
        APPLY_URL,
        json={
            "name": "Tutor Max",
            "relationship": "parent",
            "phone": "+34 600 000 000",
            "patient_ids": [str(uuid4()) for _ in range(11)],
        },
        headers=auth_headers,
    )
    assert res.status_code == 422


# --- Endpoint C0: GET /patients/{patient_id}/family ----------------------


@pytest.mark.asyncio
async def test_get_family_requires_both_permissions(
    client: AsyncClient, db_session, test_clinic: Clinic
):
    p = await _make_patient(db_session, test_clinic.id, first_name="Paula", last_name="Diaz")
    only_emergency = await _headers_for_permissions(
        db_session, test_clinic.id, ["patients_clinical.emergency.read"]
    )
    only_patients = await _headers_for_permissions(db_session, test_clinic.id, ["patients.read"])
    for headers in (only_emergency, only_patients):
        res = await client.get(FAMILY_URL.format(patient_id=p.id), headers=headers)
        assert res.status_code == 403, res.text


@pytest.mark.asyncio
async def test_get_family_derived_siblings_and_suggestions_masked_and_tenant_isolated(
    client: AsyncClient, auth_headers: dict, db_session, test_clinic: Clinic
):
    origin = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Clara",
        last_name="Rios",
        phone="+34 655 111 222",
        address={"street": "Calle Mayor 10", "postal_code": "28001", "city": "Madrid"},
    )
    derived_sibling = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Bruno",
        last_name="Rios",
        phone="+34 655 111 222",
    )
    phone_suggestion = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Alma",
        last_name="Rios",
        phone="655111222",
    )
    address_suggestion = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Diego",
        last_name="Rios",
        phone="+34 699 000 000",
        address={"street": "calle mayor 10", "postal_code": "28001", "city": "Madrid"},
    )
    unrelated = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Otro",
        last_name="Paciente",
        phone="+34 611 000 999",
    )

    # Same guardian DNI (different formatting) on origin and derived_sibling
    await PatientsClinicalService.upsert_legal_guardian(
        db_session,
        test_clinic.id,
        origin.id,
        {
            "name": "Isabel Rios",
            "relationship": "parent",
            "dni": "12.345.678-Z",
            "phone": "+34 655 111 222",
        },
    )
    await PatientsClinicalService.upsert_legal_guardian(
        db_session,
        test_clinic.id,
        derived_sibling.id,
        {
            "name": "Isabel Rios",
            "relationship": "parent",
            "dni": "12345678z",
            "phone": "+34 655 111 222",
        },
    )

    # Another clinic patient with same guardian DNI and phone must never leak
    other_clinic = Clinic(id=uuid4(), name="Clinic B", tax_id="B99999992")
    db_session.add(other_clinic)
    await db_session.flush()
    other_patient = await _make_patient(
        db_session,
        other_clinic.id,
        first_name="Leak",
        last_name="Rios",
        phone="+34 655 111 222",
        address={"street": "Calle Mayor 10", "postal_code": "28001", "city": "Madrid"},
    )
    await PatientsClinicalService.upsert_legal_guardian(
        db_session,
        other_clinic.id,
        other_patient.id,
        {
            "name": "Isabel Rios",
            "relationship": "parent",
            "dni": "12345678Z",
            "phone": "+34 655 111 222",
        },
    )
    await db_session.commit()

    res = await client.get(FAMILY_URL.format(patient_id=origin.id), headers=auth_headers)
    assert res.status_code == 200, res.text
    data = res.json()["data"]

    # Raw DNI must never appear unmasked in response
    assert "12345678" not in res.text
    assert "12.345.678" not in res.text

    derived_ids = [item["patient_id"] for item in data["derived_siblings"]]
    assert derived_ids == [str(derived_sibling.id)]
    assert data["derived_siblings"][0]["is_suggestion"] is False
    assert data["derived_siblings"][0]["guardian_dni_masked"].endswith("678z") or data[
        "derived_siblings"
    ][0]["guardian_dni_masked"].endswith("678Z")

    sugg_by_id = {item["patient_id"]: item for item in data["suggestions"]}
    assert set(sugg_by_id.keys()) == {str(phone_suggestion.id), str(address_suggestion.id)}
    assert sugg_by_id[str(phone_suggestion.id)]["is_suggestion"] is True
    assert "same_phone" in sugg_by_id[str(phone_suggestion.id)]["match_reasons"]
    assert sugg_by_id[str(address_suggestion.id)]["is_suggestion"] is True
    assert "same_address" in sugg_by_id[str(address_suggestion.id)]["match_reasons"]

    logs = (
        (
            await db_session.execute(
                select(PatientAccessLog).where(
                    PatientAccessLog.clinic_id == test_clinic.id,
                    PatientAccessLog.patient_id.in_(
                        [derived_sibling.id, phone_suggestion.id, address_suggestion.id]
                    ),
                    PatientAccessLog.resource == "patient_record",
                )
            )
        )
        .scalars()
        .all()
    )
    assert {log.patient_id for log in logs} == {
        derived_sibling.id,
        phone_suggestion.id,
        address_suggestion.id,
    }

    # Unrelated and other-clinic patients are excluded
    all_returned = set(derived_ids) | set(sugg_by_id.keys())
    assert str(unrelated.id) not in all_returned
    assert str(other_patient.id) not in all_returned


@pytest.mark.asyncio
async def test_family_suggestions_filter_before_candidate_limit(
    client: AsyncClient, auth_headers: dict, db_session, test_clinic: Clinic
):
    origin = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Ana",
        last_name="Origen",
        phone="655 111 222",
        address={"street": "Calle Mayor 10", "postal_code": "28001"},
    )
    for i in range(120):
        await _make_patient(
            db_session,
            test_clinic.id,
            first_name="Ficticio",
            last_name=f"Anterior{i:03}",
            address={"street": f"Otra calle {i}", "postal_code": "28001"},
        )
    sibling = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Luis",
        last_name="Zapata",
        phone="655111222",
        address={"street": "calle mayor 10", "postal_code": "28001"},
    )
    await db_session.commit()
    response = await client.get(FAMILY_URL.format(patient_id=origin.id), headers=auth_headers)
    assert response.status_code == 200, response.text
    suggestions = response.json()["data"]["suggestions"]
    assert [item["patient_id"] for item in suggestions] == [str(sibling.id)]
    assert set(suggestions[0]["match_reasons"]) == {"same_phone", "same_address"}
    assert all(item["is_suggestion"] for item in suggestions)


@pytest.mark.asyncio
async def test_family_matches_secondary_phone_and_city_without_postal_code(
    client: AsyncClient, auth_headers: dict, db_session, test_clinic: Clinic
):
    origin = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Ana",
        last_name="Origen",
        phone="655 111 222",
        address={"street": "Calle Sol", "city": "Málaga"},
    )
    sibling = await _make_patient(
        db_session,
        test_clinic.id,
        first_name="Luis",
        last_name="Hermano",
        secondary_phones=[{"number": "+34 655 111 222"}],
        address={"street": "calle sol", "city": "malaga", "postal_code": "29001"},
    )
    await db_session.commit()
    response = await client.get(FAMILY_URL.format(patient_id=origin.id), headers=auth_headers)
    assert response.status_code == 200, response.text
    suggestions = response.json()["data"]["suggestions"]
    assert [item["patient_id"] for item in suggestions] == [str(sibling.id)]
    assert set(suggestions[0]["match_reasons"]) == {"same_phone", "same_address"}
