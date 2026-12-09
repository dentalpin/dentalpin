"""Creating a new default series must unset the previous default of that type.

``InvoiceSeriesService.create_series`` locked existing default rows with
``SELECT ... FOR UPDATE`` and left a comment saying SQLAlchemy would handle the
update on flush, without ever flipping ``is_default = False`` on them. Two
active default series for the same ``series_type`` remained in the table, so
``get_default_series`` (``scalar_one_or_none``) crashed with
``MultipleResultsFound`` (500) whenever an invoice was issued without an
explicit ``series_id``.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, User
from app.modules.billing.models import Invoice, InvoiceItem
from app.modules.patients.models import Patient


@pytest.mark.asyncio
async def test_creating_default_series_unsets_previous_default_and_issues_invoice(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    first = await client.post(
        "/api/v1/billing/series",
        json={"prefix": "FAC", "series_type": "invoice", "is_default": True},
        headers=auth_headers,
    )
    assert first.status_code == 201, first.text
    first_id = first.json()["data"]["id"]

    second = await client.post(
        "/api/v1/billing/series",
        json={"prefix": "FAC2", "series_type": "invoice", "is_default": True},
        headers=auth_headers,
    )
    assert second.status_code == 201, second.text
    second_id = second.json()["data"]["id"]

    listing = await client.get(
        "/api/v1/billing/series",
        params={"series_type": "invoice"},
        headers=auth_headers,
    )
    assert listing.status_code == 200, listing.text
    by_id = {row["id"]: row for row in listing.json()["data"]}
    assert by_id[first_id]["is_default"] is False
    assert by_id[second_id]["is_default"] is True

    # Issuing an invoice without an explicit series_id uses get_default_series;
    # with two active defaults it used to crash with MultipleResultsFound.
    user_id = (await db_session.execute(select(User))).scalars().first().id
    inv = Invoice(
        id=uuid4(),
        clinic_id=test_clinic.id,
        patient_id=test_patient.id,
        status="draft",
        billing_name="Cliente Test",
        billing_tax_id="B12345678",
        subtotal=Decimal("100.00"),
        total=Decimal("100.00"),
        created_by=user_id,
    )
    db_session.add(inv)
    await db_session.flush()
    db_session.add(
        InvoiceItem(
            id=uuid4(),
            clinic_id=test_clinic.id,
            invoice_id=inv.id,
            description="Servicio",
            unit_price=Decimal("100.00"),
            quantity=1,
            vat_rate=0.0,
            line_subtotal=Decimal("100.00"),
            line_tax=Decimal("0.00"),
            line_total=Decimal("100.00"),
            display_order=0,
        )
    )
    await db_session.commit()

    issued = await client.post(
        f"/api/v1/billing/invoices/{inv.id}/issue",
        json={},
        headers=auth_headers,
    )
    assert issued.status_code == 200, issued.text
    assert issued.json()["data"]["series_id"] == second_id
    assert issued.json()["data"]["invoice_number"].startswith("FAC2-")


@pytest.mark.asyncio
async def test_creating_default_series_only_unsets_same_series_type(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
) -> None:
    inv_series = await client.post(
        "/api/v1/billing/series",
        json={"prefix": "FAC", "series_type": "invoice", "is_default": True},
        headers=auth_headers,
    )
    assert inv_series.status_code == 201, inv_series.text
    inv_id = inv_series.json()["data"]["id"]

    cn_series = await client.post(
        "/api/v1/billing/series",
        json={"prefix": "RECT", "series_type": "credit_note", "is_default": True},
        headers=auth_headers,
    )
    assert cn_series.status_code == 201, cn_series.text
    cn_id = cn_series.json()["data"]["id"]

    listing = await client.get("/api/v1/billing/series", headers=auth_headers)
    assert listing.status_code == 200, listing.text
    by_id = {row["id"]: row for row in listing.json()["data"]}
    assert by_id[inv_id]["is_default"] is True
    assert by_id[cn_id]["is_default"] is True


@pytest.mark.asyncio
async def test_duplicate_prefix_default_series_preserves_existing_default(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
) -> None:
    first = await client.post(
        "/api/v1/billing/series",
        json={"prefix": "FAC", "series_type": "invoice", "is_default": True},
        headers=auth_headers,
    )
    assert first.status_code == 201, first.text
    first_id = first.json()["data"]["id"]

    clash = await client.post(
        "/api/v1/billing/series",
        json={"prefix": "FAC", "series_type": "invoice", "is_default": True},
        headers=auth_headers,
    )
    assert clash.status_code == 409, clash.text

    listing = await client.get("/api/v1/billing/series", headers=auth_headers)
    assert listing.status_code == 200, listing.text
    by_id = {row["id"]: row for row in listing.json()["data"]}
    assert by_id[first_id]["is_default"] is True
