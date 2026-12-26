"""``GET /billing/invoices?sort=`` for a patient's invoice table.

The patient file lets the user sort by every column. ``date`` is the date
shown (issue date, or creation date for drafts), ``status`` follows the
workflow, and ``balance_due`` is computed so it is sorted server-side for
one patient across pages, not just over the visible page.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.billing.models import Invoice
from app.modules.patients.models import Patient

# number, status, issue_date, total, historical
ROWS = [
    ("INV-C", "paid", date(2025, 5, 28), "80", False),
    ("INV-A", "issued", date(2026, 9, 30), "300", False),
    ("INV-D", "issued", date(2026, 5, 20), "120", False),
    ("HIST-B", "issued", date(2025, 6, 19), "80", True),
]


async def _seed(db: AsyncSession, clinic: Clinic, user_id: str) -> Patient:
    patient = Patient(id=uuid4(), clinic_id=clinic.id, first_name="Test", last_name="Patient")
    db.add(patient)
    await db.flush()
    for n, (number, status, issued, total, historical) in enumerate(ROWS, start=1):
        db.add(
            Invoice(
                id=uuid4(),
                clinic_id=clinic.id,
                patient_id=patient.id,
                invoice_number=number,
                sequential_number=n,
                status=status,
                issue_date=issued,
                is_historical=historical,
                billing_name="X",
                billing_tax_id="A28000000",
                subtotal=Decimal(total),
                total=Decimal(total),
                created_by=user_id,
                issued_by=user_id,
                # Migrated rows share one creation moment.
                created_at=datetime(2026, 12, 14, 9, 0, tzinfo=UTC),
            )
        )
    # A draft has no issue date: it sorts by its creation date.
    db.add(
        Invoice(
            id=uuid4(),
            clinic_id=clinic.id,
            patient_id=patient.id,
            invoice_number=None,
            sequential_number=99,
            status="draft",
            issue_date=None,
            billing_name="X",
            billing_tax_id="A28000000",
            subtotal=Decimal("50"),
            total=Decimal("50"),
            created_by=user_id,
            created_at=datetime(2026, 12, 20, 9, 0, tzinfo=UTC),
        )
    )
    await db.commit()
    return patient


async def _list(client: AsyncClient, headers: dict, patient: Patient, **params) -> list[str]:
    r = await client.get(
        "/api/v1/billing/invoices",
        params={"patient_id": str(patient.id), **params},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    return [i["invoice_number"] or "DRAFT" for i in r.json()["data"]]


@pytest.fixture
async def patient(client, auth_headers, test_clinic, db_session) -> Patient:
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    return await _seed(db_session, test_clinic, me.json()["data"]["user"]["id"])


@pytest.mark.asyncio
async def test_sort_by_displayed_date(client, auth_headers, patient) -> None:
    assert await _list(client, auth_headers, patient, sort="date:desc") == [
        "DRAFT",
        "INV-A",
        "INV-D",
        "HIST-B",
        "INV-C",
    ]
    assert await _list(client, auth_headers, patient, sort="date:asc") == [
        "INV-C",
        "HIST-B",
        "INV-D",
        "INV-A",
        "DRAFT",
    ]


@pytest.mark.asyncio
async def test_sort_by_number_total_and_status(client, auth_headers, patient) -> None:
    asc = await _list(client, auth_headers, patient, sort="invoice_number:asc")
    assert asc == ["HIST-B", "INV-A", "INV-C", "INV-D", "DRAFT"]

    by_total = await _list(client, auth_headers, patient, sort="total:desc")
    assert by_total[:2] == ["INV-A", "INV-D"]
    # Equal totals (80) keep a stable order: newest first, then id.
    assert by_total == await _list(client, auth_headers, patient, sort="total:desc")

    by_status = await _list(client, auth_headers, patient, sort="status:asc")
    assert by_status[0] == "DRAFT"
    assert by_status[-1] == "INV-C"  # paid after the issued ones


@pytest.mark.asyncio
async def test_sort_by_balance_spans_pages(client, auth_headers, patient) -> None:
    # Balances: INV-A 300, INV-D 120, INV-C 80 (no payments), DRAFT 50,
    # HIST-B 0 (historical invoices owe nothing).
    first = await _list(client, auth_headers, patient, sort="balance_due:desc", page=1, page_size=2)
    second = await _list(
        client, auth_headers, patient, sort="balance_due:desc", page=2, page_size=2
    )
    last = await _list(client, auth_headers, patient, sort="balance_due:desc", page=3, page_size=2)
    assert first == ["INV-A", "INV-D"]
    assert second == ["INV-C", "DRAFT"]
    assert last == ["HIST-B"]
    assert (await _list(client, auth_headers, patient, sort="balance_due:asc"))[0] == "HIST-B"


@pytest.mark.asyncio
async def test_balance_sort_needs_a_patient_and_a_valid_direction(
    client, auth_headers, patient
) -> None:
    r = await client.get(
        "/api/v1/billing/invoices", params={"sort": "balance_due:desc"}, headers=auth_headers
    )
    assert r.status_code == 422
    r = await client.get(
        "/api/v1/billing/invoices",
        params={"patient_id": str(patient.id), "sort": "balance_due:sideways"},
        headers=auth_headers,
    )
    assert r.status_code == 422
