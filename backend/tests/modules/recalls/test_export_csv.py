"""``GET /recalls/export.csv`` follows the list it is started from (#1551).

The patient summary opens the call list with ``?patient_id=``; Export CSV
there used to return every recall of the clinic, because the endpoint did
not take ``patient_id``. The ``professional`` column held the user's UUID.
"""

from __future__ import annotations

import csv
import io
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.modules.patients.models import Patient


@pytest.mark.asyncio
async def test_export_applies_patient_filter_and_names_the_professional(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    db_session: AsyncSession,
):
    doc = User(email="laura@example.com", password_hash="x", first_name="Laura", last_name="Gil")
    db_session.add(doc)
    await db_session.flush()
    db_session.add(
        ClinicMembership(id=uuid4(), user_id=doc.id, clinic_id=test_clinic.id, role="dentist")
    )
    patients = [
        Patient(
            id=uuid4(),
            clinic_id=test_clinic.id,
            first_name=f"Ana{i}",
            last_name="Lopez",
            phone=f"+3461100000{i}",
        )
        for i in range(3)
    ]
    db_session.add_all(patients)
    await db_session.commit()

    for i, p in enumerate(patients):
        res = await client.post(
            "/api/v1/recalls/",
            json={
                "patient_id": str(p.id),
                "due_month": "2027-01-01",
                "reason": "hygiene",
                # The last one has nobody assigned: an empty cell.
                "assigned_professional_id": str(doc.id) if i < 2 else None,
            },
            headers=auth_headers,
        )
        assert res.status_code == 201, res.text

    params = {"month": "2027-01-01", "status": "pending"}

    listed = await client.get(
        "/api/v1/recalls/",
        params={**params, "patient_id": str(patients[0].id)},
        headers=auth_headers,
    )
    assert listed.json()["total"] == 1

    res = await client.get(
        "/api/v1/recalls/export.csv",
        params={**params, "patient_id": str(patients[0].id)},
        headers=auth_headers,
    )
    assert res.status_code == 200, res.text
    rows = list(csv.DictReader(io.StringIO(res.text)))
    assert [r["patient"] for r in rows] == ["Ana0 Lopez"]
    assert rows[0]["professional"] == "Laura Gil"

    # Without the patient filter: every recall, unassigned one blank.
    res = await client.get("/api/v1/recalls/export.csv", params=params, headers=auth_headers)
    rows = {r["patient"]: r["professional"] for r in csv.DictReader(io.StringIO(res.text))}
    assert rows == {"Ana0 Lopez": "Laura Gil", "Ana1 Lopez": "Laura Gil", "Ana2 Lopez": ""}


@pytest.mark.asyncio
async def test_export_opens_in_excel_and_speaks_the_users_language(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    db_session: AsyncSession,
):
    """#1828: without a UTF-8 BOM Excel reads the file as ANSI ("JosÃ©"),
    and reason/priority/status came out as the stored codes the list
    never shows."""
    patient = Patient(id=uuid4(), clinic_id=test_clinic.id, first_name="José", last_name="Muñoz")
    db_session.add(patient)
    await db_session.commit()
    res = await client.post(
        "/api/v1/recalls/",
        json={
            "patient_id": str(patient.id),
            "due_month": "2027-02-01",
            "reason": "ortho_review",
            "priority": "high",
        },
        headers=auth_headers,
    )
    assert res.status_code == 201, res.text

    res = await client.get(
        "/api/v1/recalls/export.csv", params={"locale": "es"}, headers=auth_headers
    )
    assert res.status_code == 200, res.text
    assert res.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.DictReader(io.StringIO(res.content.decode("utf-8-sig"))))
    assert rows[0]["patient"] == "José Muñoz"
    assert (rows[0]["reason"], rows[0]["priority"], rows[0]["status"]) == (
        "Revisión ortodoncia",
        "Alta",
        "Pendiente",
    )

    # A language the module has no words for reads English; an unknown
    # code (none exist today) would print as itself.
    res = await client.get(
        "/api/v1/recalls/export.csv", params={"locale": "zh-CN"}, headers=auth_headers
    )
    row = next(csv.DictReader(io.StringIO(res.content.decode("utf-8-sig"))))
    assert (row["reason"], row["priority"], row["status"]) == ("Ortho review", "High", "Pending")


def test_csv_labels_cover_every_code_in_every_recalls_locale():
    from app.modules.recalls.csv_labels import recall_label
    from app.modules.recalls.models import PRIORITIES, REASONS, STATUSES

    for lang in ("ar", "de", "en", "es", "fa", "fr", "hi", "hu", "it", "pl", "pt", "ta", "te"):
        for field, codes in (("reasons", REASONS), ("priority", PRIORITIES), ("status", STATUSES)):
            for code in codes:
                assert recall_label(field, code, lang) not in ("", code), (lang, field, code)
