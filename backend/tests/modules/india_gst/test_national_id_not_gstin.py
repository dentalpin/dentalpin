"""A patient's national ID is not a recipient GSTIN (#1684).

Issuing copies the patient's billing data before the country hook runs
(#1627). For India only the explicit billing tax ID is the recipient GSTIN;
an Aadhaar number in ``national_id`` must leave the invoice B2C.
"""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.india_gst.models import IndiaGstSettings
from app.modules.patients.models import Patient
from tests.modules.india_gst.test_hook_issue import _create_and_add_item, _make_catalog_item

AADHAAR = "123456789012"


async def _issue(client, auth_headers, db_session, settings, patient) -> object:
    vat, item = await _make_catalog_item(db_session, settings.clinic_id, rate=18.0)
    invoice_id, _ = await _create_and_add_item(client, auth_headers, patient.id, vat.id, item.id)
    r = await client.put(
        f"/api/v1/india_gst/invoices/{invoice_id}",
        json={"place_of_supply": "33"},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    return await client.post(
        f"/api/v1/billing/invoices/{invoice_id}/issue", json={}, headers=auth_headers
    )


async def test_national_id_issues_as_b2c_without_gstin(
    client: AsyncClient,
    auth_headers,
    db_session: AsyncSession,
    india_gst_settings: IndiaGstSettings,
    test_patient: Patient,
):
    test_patient.national_id = AADHAAR
    test_patient.national_id_type = "other"
    test_patient.billing_tax_id = None
    await db_session.commit()

    r = await _issue(client, auth_headers, db_session, india_gst_settings, test_patient)

    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["status"] == "issued"
    assert data["billing_tax_id"] is None
    assert data["compliance_data"]["IN"]["recipient"]["gstin"] is None

    r = await client.get("/api/v1/india_gst/reports/transactions", headers=auth_headers)
    assert r.status_code == 200, r.text
    rows = r.json()["data"]
    assert [row["recipient_gstin"] for row in rows] == [None]


async def test_explicit_billing_tax_id_is_still_checked_as_gstin(
    client: AsyncClient,
    auth_headers,
    db_session: AsyncSession,
    india_gst_settings: IndiaGstSettings,
    test_patient: Patient,
):
    test_patient.national_id = AADHAAR
    test_patient.national_id_type = "other"
    test_patient.billing_tax_id = "NOT-A-GSTIN"
    await db_session.commit()

    r = await _issue(client, auth_headers, db_session, india_gst_settings, test_patient)

    assert r.status_code == 400, r.text
    assert "recipient GSTIN format is invalid" in r.text


async def test_explicit_valid_gstin_is_the_recipient(
    client: AsyncClient,
    auth_headers,
    db_session: AsyncSession,
    india_gst_settings: IndiaGstSettings,
    test_patient: Patient,
):
    test_patient.national_id = AADHAAR
    test_patient.national_id_type = "other"
    test_patient.billing_tax_id = "33ABCDE1234F1Z7"
    await db_session.commit()

    r = await _issue(client, auth_headers, db_session, india_gst_settings, test_patient)

    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["billing_tax_id"] == "33ABCDE1234F1Z7"
    assert data["compliance_data"]["IN"]["recipient"]["gstin"] == "33ABCDE1234F1Z7"
