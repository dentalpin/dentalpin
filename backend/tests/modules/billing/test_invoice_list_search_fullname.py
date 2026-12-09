"""``GET /billing/invoices?search=`` finds a patient by full name (#1372).

The search used to match the whole string against ``invoice_number``,
``first_name`` and ``last_name`` one at a time, so "Daniel García"
matched none of them. Now every whitespace-separated term must match
one of those fields, as in the patient list.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.billing.models import Invoice
from app.modules.patients.models import Patient


async def _seed(db: AsyncSession, clinic: Clinic, user_id: str) -> None:
    daniel = Patient(id=uuid4(), clinic_id=clinic.id, first_name="Daniel", last_name="García López")
    other = Patient(id=uuid4(), clinic_id=clinic.id, first_name="Daniela", last_name="Ruiz")
    db.add_all([daniel, other])
    await db.flush()
    for n, patient in enumerate([daniel, other], start=1):
        db.add(
            Invoice(
                id=uuid4(),
                clinic_id=clinic.id,
                patient_id=patient.id,
                invoice_number=f"FAC-2026-000{n}",
                sequential_number=n,
                status="issued",
                issue_date=date.today(),
                billing_name="X",
                billing_tax_id="A28000000",
                subtotal=Decimal("100"),
                total=Decimal("100"),
                created_by=user_id,
                issued_by=user_id,
            )
        )
    await db.commit()


async def _numbers(client: AsyncClient, auth_headers: dict, search: str) -> list[str]:
    r = await client.get(
        "/api/v1/billing/invoices", params={"search": search}, headers=auth_headers
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == len(body["data"])
    return sorted(i["invoice_number"] for i in body["data"])


@pytest.mark.asyncio
async def test_invoice_search_matches_full_name_in_either_order(
    client: AsyncClient,
    auth_headers: dict[str, str],
    test_clinic: Clinic,
    db_session: AsyncSession,
) -> None:
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    await _seed(db_session, test_clinic, me.json()["data"]["user"]["id"])

    assert await _numbers(client, auth_headers, "Daniel García") == ["FAC-2026-0001"]
    assert await _numbers(client, auth_headers, "García Daniel") == ["FAC-2026-0001"]
    # Partial double surname, mixed case.
    assert await _numbers(client, auth_headers, "daniel lóp") == ["FAC-2026-0001"]
    # A single term still matches a name or the invoice number.
    assert await _numbers(client, auth_headers, "Daniel") == ["FAC-2026-0001", "FAC-2026-0002"]
    assert await _numbers(client, auth_headers, "2026-0002") == ["FAC-2026-0002"]
    # Every term must match some field ("Daniel" is a substring of "Daniela").
    assert await _numbers(client, auth_headers, "Daniel Ruiz") == ["FAC-2026-0002"]
    assert await _numbers(client, auth_headers, "Daniel Pérez") == []
