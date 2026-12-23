"""GST reconciliation report: totals reconcile against persisted splits."""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import TreatmentCatalogItem, TreatmentCategory, VatType
from app.modules.india_gst.models import IndiaGstSettings
from app.modules.patients.models import Patient


async def _issue_invoice(
    client: AsyncClient,
    auth_headers,
    db_session: AsyncSession,
    clinic_id,
    patient_id,
    *,
    place_of_supply: str,
) -> str:
    vat = VatType(clinic_id=clinic_id, names={"en": "GST 18%"}, rate=18.0)
    category = TreatmentCategory(
        clinic_id=clinic_id,
        key=f"restorative-{place_of_supply}",
        names={"en": "Restorative"},
    )
    db_session.add_all([vat, category])
    await db_session.flush()
    item = TreatmentCatalogItem(
        clinic_id=clinic_id,
        category_id=category.id,
        internal_code=f"CROWN-{place_of_supply}",
        names={"en": "Crown"},
        default_price="1000.00",
        vat_type_id=vat.id,
    )
    db_session.add(item)
    await db_session.commit()

    r = await client.post(
        "/api/v1/billing/invoices", json={"patient_id": str(patient_id)}, headers=auth_headers
    )
    invoice_id = r.json()["data"]["id"]
    await client.post(
        f"/api/v1/billing/invoices/{invoice_id}/items",
        json={
            "description": "Crown",
            "catalog_item_id": str(item.id),
            "unit_price": "1000.00",
            "quantity": 1,
            "vat_type_id": str(vat.id),
        },
        headers=auth_headers,
    )
    await client.put(
        f"/api/v1/india_gst/invoices/{invoice_id}",
        json={"place_of_supply": place_of_supply},
        headers=auth_headers,
    )
    r = await client.post(
        f"/api/v1/billing/invoices/{invoice_id}/issue", json={}, headers=auth_headers
    )
    assert r.status_code == 200, r.text
    return invoice_id


async def test_summary_totals_reconcile_intra_and_inter(
    client: AsyncClient,
    auth_headers,
    db_session: AsyncSession,
    india_gst_settings: IndiaGstSettings,
    test_patient: Patient,
):
    await _issue_invoice(
        client,
        auth_headers,
        db_session,
        india_gst_settings.clinic_id,
        test_patient.id,
        place_of_supply="33",
    )
    await _issue_invoice(
        client,
        auth_headers,
        db_session,
        india_gst_settings.clinic_id,
        test_patient.id,
        place_of_supply="29",
    )

    r = await client.get("/api/v1/india_gst/reports/summary", headers=auth_headers)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["cgst_total"] == "90.00"
    assert data["sgst_total"] == "90.00"
    assert data["igst_total"] == "180.00"
    assert data["invoice_count"] == 2
    assert data["credit_note_count"] == 0

    r = await client.get("/api/v1/india_gst/reports/transactions", headers=auth_headers)
    assert len(r.json()["data"]) == 2

    r = await client.get("/api/v1/india_gst/reports/export", headers=auth_headers)
    assert r.status_code == 200
    assert b"gst_document_number" in r.content


async def test_csv_export_neutralizes_formula_injection(
    client: AsyncClient,
    auth_headers,
    db_session: AsyncSession,
    india_gst_settings: IndiaGstSettings,
    test_patient: Patient,
):
    """User-controlled columns (recipient GSTIN, document number) must
    be prefixed with ``'`` when they start with ``=`` ``+`` ``-`` ``@``
    to prevent spreadsheet formula injection."""
    import uuid

    from app.modules.billing.models import Invoice
    from app.modules.catalog.models import TreatmentCategory, VatType

    vat = VatType(clinic_id=india_gst_settings.clinic_id, names={"en": "GST 18%"}, rate=18.0)
    category = TreatmentCategory(
        clinic_id=india_gst_settings.clinic_id, key="formula-test", names={"en": "Test"}
    )
    db_session.add_all([vat, category])
    await db_session.flush()
    item = TreatmentCatalogItem(
        clinic_id=india_gst_settings.clinic_id,
        category_id=category.id,
        internal_code="FORMULA-01",
        names={"en": "Test item"},
        default_price="1000.00",
        vat_type_id=vat.id,
    )
    db_session.add(item)
    await db_session.commit()

    r = await client.post(
        "/api/v1/billing/invoices", json={"patient_id": str(test_patient.id)}, headers=auth_headers
    )
    invoice_id = r.json()["data"]["id"]
    await client.post(
        f"/api/v1/billing/invoices/{invoice_id}/items",
        json={
            "description": "Test",
            "catalog_item_id": str(item.id),
            "unit_price": "1000.00",
            "quantity": 1,
            "vat_type_id": str(vat.id),
        },
        headers=auth_headers,
    )
    await client.put(
        f"/api/v1/india_gst/invoices/{invoice_id}",
        json={"place_of_supply": "33"},
        headers=auth_headers,
    )
    r = await client.post(
        f"/api/v1/billing/invoices/{invoice_id}/issue", json={}, headers=auth_headers
    )
    assert r.status_code == 200, r.text

    # Tamper with the issued invoice's compliance_data to inject a
    # formula-prefix GST document number and recipient GSTIN.
    inv_q = await db_session.execute(select(Invoice).where(Invoice.id == uuid.UUID(invoice_id)))
    inv = inv_q.scalar_one()
    cd = dict(inv.compliance_data or {})
    india = dict(cd.get("IN") or {})
    india["gst_document_number"] = "=cmd|' /C calc'!A0"
    cd["IN"] = india
    inv.compliance_data = cd
    inv.billing_tax_id = "@evil_gstin"
    await db_session.commit()

    r = await client.get("/api/v1/india_gst/reports/export", headers=auth_headers)
    assert r.status_code == 200
    csv_text = r.content.decode("utf-8")
    assert "'=cmd" in csv_text
    assert "'@evil_gstin" in csv_text


async def test_report_excludes_imported_historical_invoices(
    client: AsyncClient,
    auth_headers,
    db_session: AsyncSession,
    india_gst_settings: IndiaGstSettings,
    test_patient: Patient,
):
    """Invoices brought in by the migration importer (``is_historical``)
    carry no GST split rows. They stay out of the summary, the
    transactions list and the CSV, as they do in the accountant export."""
    from uuid import uuid4

    from app.core.auth.models import User
    from app.modules.migration_import.mappers.base import MapperContext, MappingResolver
    from app.modules.migration_import.mappers.fiscal_document import FiscalDocumentMapper
    from app.modules.migration_import.models import ImportJob

    clinic_id = india_gst_settings.clinic_id
    await _issue_invoice(
        client, auth_headers, db_session, clinic_id, test_patient.id, place_of_supply="33"
    )

    actor = await db_session.scalar(select(User.id))
    job = ImportJob(
        clinic_id=clinic_id,
        created_by=actor,
        original_filename="old.dpm",
        file_path="/tmp/old.dpm",
    )
    db_session.add(job)
    await db_session.flush()
    resolver = MappingResolver(db_session, clinic_id, job.id)
    patient_uuid = str(uuid4())
    await resolver.set(
        entity_type="patient",
        canonical_uuid=patient_uuid,
        source_system="synthetic",
        dentalpin_table="patients",
        dentalpin_id=test_patient.id,
    )
    ctx = MapperContext(db_session, clinic_id, job.id, resolver, False, actor)
    for number in ("100", "101"):
        await FiscalDocumentMapper().apply(
            ctx,
            payload={
                "patient_uuid": patient_uuid,
                "document_date": "2023-10-01",
                "number": number,
                "series": "OLD",
                "status": "paid",
                "total": "1180.00",
                "subtotal": "1000.00",
                "tax_total": "180.00",
            },
            entity_type="fiscal_document",
            raw={},
            canonical_uuid=str(uuid4()),
            source_id=number,
            source_system="synthetic",
        )
    await db_session.commit()

    r = await client.get("/api/v1/india_gst/reports/summary", headers=auth_headers)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["invoice_count"] == 1
    assert [b["state_code"] for b in data["by_place_of_supply"]] == ["33"]

    r = await client.get("/api/v1/india_gst/reports/transactions", headers=auth_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["data"]) == 1
    assert body["total"] == 1

    r = await client.get("/api/v1/india_gst/reports/export", headers=auth_headers)
    assert r.status_code == 200
    lines = r.content.decode("utf-8").strip().splitlines()
    assert len(lines) == 2, lines
    assert "2023-10-01" not in r.content.decode("utf-8")
