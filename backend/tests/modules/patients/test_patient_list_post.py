"""POST list accepts large intersections and matches GET semantics."""

from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.patients.models import Patient
from app.modules.patients.schemas import MAX_PATIENT_LIST_IDS


@pytest.mark.asyncio
async def test_post_patient_list_intersection_filters_and_pagination(
    client, auth_headers, db_session: AsyncSession, test_clinic: Clinic
):
    patients = [
        Patient(
            id=uuid4(),
            clinic_id=test_clinic.id,
            first_name="Test",
            last_name=f"Patient {i:03d}",
            status="active",
        )
        for i in range(310)
    ]
    db_session.add_all(patients)
    await db_session.commit()
    ids = [str(patient.id) for patient in patients]
    params = {
        "page": 2,
        "page_size": 25,
        "search": "Test",
        "status": "active",
        "sort": "last_name:asc",
    }
    response = await client.post(
        "/api/v1/patients/search", params=params, json={"patient_ids": ids}, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["total"] == 310
    assert len(result["data"]) == 25
    get_response = await client.get(
        "/api/v1/patients",
        params=[*params.items(), *(("patient_ids", value) for value in ids)],
        headers=auth_headers,
    )
    assert get_response.status_code == 200
    assert [row["id"] for row in result["data"]] == [
        row["id"] for row in get_response.json()["data"]
    ]
    empty = await client.post(
        "/api/v1/patients/search", json={"patient_ids": []}, headers=auth_headers
    )
    assert empty.status_code == 200
    assert empty.json()["total"] == 0
    unauthenticated = await client.post("/api/v1/patients/search", json={"patient_ids": ids})
    assert unauthenticated.status_code in (401, 403)


@pytest.mark.asyncio
async def test_post_patient_list_rejects_too_many_ids(client, auth_headers, test_clinic):
    response = await client.post(
        "/api/v1/patients/search",
        json={"patient_ids": [str(uuid4())] * (MAX_PATIENT_LIST_IDS + 1)},
        headers=auth_headers,
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_post_patient_list_excludes_other_clinic(
    client, auth_headers, db_session: AsyncSession, test_clinic: Clinic
):
    other = Clinic(id=uuid4(), name="Other", tax_id=uuid4().hex[:8])
    own = Patient(id=uuid4(), clinic_id=test_clinic.id, first_name="Own", last_name="Patient")
    foreign = Patient(id=uuid4(), clinic_id=other.id, first_name="Other", last_name="Patient")
    db_session.add(other)
    await db_session.flush()
    db_session.add_all([own, foreign])
    await db_session.commit()
    response = await client.post(
        "/api/v1/patients/search",
        json={"patient_ids": [str(own.id), str(foreign.id)]},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert [row["id"] for row in response.json()["data"]] == [str(own.id)]
