"""Editing a draft line stores a changed treatment, tooth and surfaces (#1465).

The edit modal lets you pick another treatment and change the tooth and
surfaces, but ``InvoiceItemUpdate`` had no field for them: the line kept
its old catalog link (the edit page lists it under the old treatment) and
the PDF kept printing the old tooth.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.catalog.models import TreatmentCatalogItem, TreatmentCategory

BASE = "/api/v1/billing/invoices"


@pytest_asyncio.fixture
async def treatments(db_session: AsyncSession, test_clinic: Clinic) -> dict[str, str]:
    """Two of this clinic's catalog items and one of another clinic."""
    other = Clinic(id=uuid4(), name="Other", tax_id="B87654321")
    db_session.add(other)
    await db_session.flush()
    own_cat = TreatmentCategory(clinic_id=test_clinic.id, key="general", names={"es": "General"})
    other_cat = TreatmentCategory(clinic_id=other.id, key="other", names={"es": "Otra"})
    db_session.add_all([own_cat, other_cat])
    await db_session.flush()
    filling = TreatmentCatalogItem(
        clinic_id=test_clinic.id,
        category_id=own_cat.id,
        internal_code="OBT",
        names={"es": "Obturación"},
    )
    endo = TreatmentCatalogItem(
        clinic_id=test_clinic.id,
        category_id=own_cat.id,
        internal_code="ENDO",
        names={"es": "Endodoncia"},
    )
    foreign = TreatmentCatalogItem(
        clinic_id=other.id, category_id=other_cat.id, internal_code="OTH", names={"es": "X"}
    )
    db_session.add_all([filling, endo, foreign])
    await db_session.commit()
    return {"filling": str(filling.id), "endo": str(endo.id), "foreign": str(foreign.id)}


async def _line(client: AsyncClient, headers: dict, patient_id, catalog_item_id: str):
    r = await client.post(BASE, json={"patient_id": str(patient_id)}, headers=headers)
    assert r.status_code == 201, r.text
    invoice_id = r.json()["data"]["id"]
    created = await client.post(
        f"{BASE}/{invoice_id}/items",
        json={
            "description": "Obturación",
            "catalog_item_id": catalog_item_id,
            "unit_price": "80",
            "tooth_number": 16,
            "surfaces": ["O"],
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return invoice_id, f"{BASE}/{invoice_id}/items/{created.json()['data']['id']}"


@pytest.mark.asyncio
async def test_edit_stores_changed_treatment_tooth_and_surfaces(
    client: AsyncClient, auth_headers, test_patient, treatments
) -> None:
    invoice_id, item_url = await _line(client, auth_headers, test_patient.id, treatments["filling"])

    # The payload the edit modal sends after picking another treatment and tooth.
    r = await client.put(
        item_url,
        json={
            "description": "Endodoncia",
            "catalog_item_id": treatments["endo"],
            "unit_price": "300",
            "quantity": 1,
            "tooth_number": 26,
            "surfaces": ["M", "O", "D"],
            "discount_type": None,
            "discount_value": None,
        },
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    returned = r.json()["data"]
    assert returned["catalog_item_id"] == treatments["endo"]
    assert returned["catalog_item"]["names"] == {"es": "Endodoncia"}

    invoice = await client.get(f"{BASE}/{invoice_id}", headers=auth_headers)
    line = invoice.json()["data"]["items"][0]
    assert line["description"] == "Endodoncia"
    assert line["catalog_item_id"] == treatments["endo"]
    assert line["catalog_item"]["names"] == {"es": "Endodoncia"}
    assert line["tooth_number"] == 26
    assert line["surfaces"] == ["M", "O", "D"]


@pytest.mark.asyncio
async def test_edit_clears_tooth_and_omitted_keys_keep_them(
    client: AsyncClient, auth_headers, test_patient, treatments
) -> None:
    invoice_id, item_url = await _line(client, auth_headers, test_patient.id, treatments["filling"])

    kept = await client.put(item_url, json={"quantity": 2}, headers=auth_headers)
    assert kept.status_code == 200, kept.text
    line = kept.json()["data"]
    assert line["catalog_item_id"] == treatments["filling"]
    assert line["tooth_number"] == 16
    assert line["surfaces"] == ["O"]

    cleared = await client.put(
        item_url, json={"tooth_number": None, "surfaces": None}, headers=auth_headers
    )
    assert cleared.status_code == 200, cleared.text
    line = cleared.json()["data"]
    assert line["tooth_number"] is None
    assert line["surfaces"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["unknown", "foreign"])
async def test_edit_rejects_a_catalog_item_that_isnt_the_clinics(
    client: AsyncClient, auth_headers, test_patient, treatments, which
) -> None:
    invoice_id, item_url = await _line(client, auth_headers, test_patient.id, treatments["filling"])
    value = str(uuid4()) if which == "unknown" else treatments["foreign"]

    r = await client.put(item_url, json={"catalog_item_id": value}, headers=auth_headers)
    assert r.status_code == 400, r.text

    invoice = await client.get(f"{BASE}/{invoice_id}", headers=auth_headers)
    assert invoice.json()["data"]["items"][0]["catalog_item_id"] == treatments["filling"]


@pytest.mark.asyncio
async def test_edit_rejects_a_tooth_out_of_range(
    client: AsyncClient, auth_headers, test_patient, treatments
) -> None:
    _, item_url = await _line(client, auth_headers, test_patient.id, treatments["filling"])
    r = await client.put(item_url, json={"tooth_number": 99}, headers=auth_headers)
    assert r.status_code == 422, r.text
