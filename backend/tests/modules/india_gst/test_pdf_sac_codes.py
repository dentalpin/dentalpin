"""The "Show SAC codes on invoice" switch drives the issued invoice PDF (#1344).

Each line's SAC code is snapshotted into ``compliance_data['IN']`` at
issue and printed under the line only when the switch was on at issue.
Driven through the real endpoints; ``_html_to_pdf`` is patched to return
the HTML, so the test does not depend on WeasyPrint.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.billing.pdf import InvoicePDFService
from app.modules.india_gst.models import IndiaGstSettings
from app.modules.patients.models import Patient

from .test_hook_issue import _create_and_add_item, _make_catalog_item


@pytest.fixture
def html_pdf(monkeypatch):
    monkeypatch.setattr(
        InvoicePDFService, "_html_to_pdf", staticmethod(lambda html: html.encode("utf-8"))
    )


async def _issue_with_sac(
    client: AsyncClient,
    auth_headers,
    db_session: AsyncSession,
    settings: IndiaGstSettings,
    patient: Patient,
) -> tuple[str, str, dict]:
    vat, item = await _make_catalog_item(db_session, settings.clinic_id, rate=18.0)
    invoice_id, item_id = await _create_and_add_item(
        client, auth_headers, patient.id, vat.id, item.id
    )
    r = await client.put(
        f"/api/v1/india_gst/invoices/{invoice_id}",
        json={
            "place_of_supply": "33",
            "items": [{"invoice_item_id": item_id, "sac_code": "999312"}],
        },
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        f"/api/v1/billing/invoices/{invoice_id}/issue", json={}, headers=auth_headers
    )
    assert r.status_code == 200, r.text
    return invoice_id, item_id, r.json()["data"]["compliance_data"]["IN"]


async def _pdf_html(client: AsyncClient, auth_headers, invoice_id: str) -> str:
    r = await client.get(
        f"/api/v1/billing/invoices/{invoice_id}/pdf?locale=en", headers=auth_headers
    )
    assert r.status_code == 200, r.text
    return r.content.decode("utf-8")


async def test_switch_on_prints_snapshotted_sac_per_line(
    client: AsyncClient,
    auth_headers,
    db_session: AsyncSession,
    india_gst_settings: IndiaGstSettings,
    test_patient: Patient,
    html_pdf,
):
    assert india_gst_settings.show_sac_on_invoice is True
    invoice_id, item_id, cd = await _issue_with_sac(
        client, auth_headers, db_session, india_gst_settings, test_patient
    )
    assert cd["line_sac_codes"] == {item_id: "999312"}

    html = await _pdf_html(client, auth_headers, invoice_id)
    assert "SAC 999312" in html


async def test_switch_off_hides_sac(
    client: AsyncClient,
    auth_headers,
    db_session: AsyncSession,
    india_gst_settings: IndiaGstSettings,
    test_patient: Patient,
    html_pdf,
):
    india_gst_settings.show_sac_on_invoice = False
    await db_session.commit()
    invoice_id, _, cd = await _issue_with_sac(
        client, auth_headers, db_session, india_gst_settings, test_patient
    )
    assert cd["show_sac_on_invoice"] is False

    html = await _pdf_html(client, auth_headers, invoice_id)
    assert "999312" not in html


async def test_later_switch_change_does_not_alter_issued_pdf(
    client: AsyncClient,
    auth_headers,
    db_session: AsyncSession,
    india_gst_settings: IndiaGstSettings,
    test_patient: Patient,
    html_pdf,
):
    invoice_id, _, _ = await _issue_with_sac(
        client, auth_headers, db_session, india_gst_settings, test_patient
    )
    r = await client.put(
        "/api/v1/india_gst/settings", json={"show_sac_on_invoice": False}, headers=auth_headers
    )
    assert r.status_code == 200, r.text

    html = await _pdf_html(client, auth_headers, invoice_id)
    assert "SAC 999312" in html
