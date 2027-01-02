"""Plan deletion, invoice protection and the earned ledger (#1963)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.auth.models import Clinic, ClinicMembership
from app.core.events import event_bus
from app.core.events.types import EventType
from app.modules.billing.models import Invoice, InvoiceItem
from app.modules.budget.models import Budget, BudgetItem
from app.modules.catalog.models import TreatmentCatalogItem, TreatmentCategory
from app.modules.odontogram.models import Treatment
from app.modules.patients.models import Patient
from app.modules.payments.models import PatientEarnedEntry, Payment, PaymentAllocation
from app.modules.payments.service import LedgerService
from app.modules.treatment_plan.models import (
    PlannedTreatmentItem,
    PlannedTreatmentItemSession,
    TreatmentPlan,
)
from app.modules.treatment_plan.service import TreatmentPlanService

pytestmark = pytest.mark.asyncio
BASE = "/api/v1/treatment_plan/treatment-plans"


async def make_plan(db, patient, user_id, catalog, amounts=(120, 80)):
    """Book two instalments through the real completion path, then simulate a reopened draft."""
    plan = TreatmentPlan(
        clinic_id=patient.clinic_id,
        patient_id=patient.id,
        created_by=user_id,
        plan_number=str(uuid4()),
        status="active",
    )
    treatment = Treatment(
        clinic_id=patient.clinic_id,
        patient_id=patient.id,
        clinical_type="crown",
        status="planned",
        recorded_at=datetime.now(UTC),
        catalog_item_id=catalog.id,
        price_snapshot=300,
    )
    item = PlannedTreatmentItem(
        clinic_id=patient.clinic_id,
        treatment_plan=plan,
        treatment=treatment,
        sessions=[
            PlannedTreatmentItemSession(sequence=i, amount=amount)
            for i, amount in enumerate((*amounts, 100), 1)
        ],
    )
    db.add(item)
    await db.flush()
    for session in item.sessions[:-1]:
        await TreatmentPlanService.complete_session(
            db, patient.clinic_id, plan.id, item.id, session.id, user_id
        )
    plan.status = "draft"
    await db.commit()
    return plan, item


@pytest.fixture
async def draft(db_session, test_patient):
    user_id = await db_session.scalar(
        select(ClinicMembership.user_id).where(ClinicMembership.clinic_id == test_patient.clinic_id)
    )
    category = TreatmentCategory(clinic_id=test_patient.clinic_id, key="test", names={"en": "Test"})
    db_session.add(category)
    await db_session.flush()
    catalog = TreatmentCatalogItem(
        clinic_id=test_patient.clinic_id,
        category_id=category.id,
        internal_code="TEST",
        names={"en": "Test"},
        default_price=100,
    )
    db_session.add(catalog)
    await db_session.flush()
    return await make_plan(db_session, test_patient, user_id, catalog)


async def invoice(db, plan, item, *, status="draft", linked=True, patient=None):
    """One unit out of three. A manual line carries no budget item."""
    line = None
    if linked:
        budget = Budget(
            clinic_id=plan.clinic_id,
            patient_id=plan.patient_id,
            created_by=plan.created_by,
            budget_number=str(uuid4()),
            valid_from=date.today(),
        )
        line = BudgetItem(
            clinic_id=plan.clinic_id,
            budget=budget,
            treatment_id=item.treatment_id,
            catalog_item_id=item.treatment.catalog_item_id,
            quantity=3,
            unit_price=100,
        )
        db.add(line)
        await db.flush()
    bill = Invoice(
        clinic_id=patient.clinic_id if patient else plan.clinic_id,
        patient_id=patient.id if patient else plan.patient_id,
        created_by=plan.created_by,
        status=status,
    )
    db.add(
        InvoiceItem(
            clinic_id=bill.clinic_id,
            invoice=bill,
            description="Test",
            unit_price=100,
            budget_item_id=line.id if line else None,
        )
    )
    await db.commit()


async def preview(client, headers, plan):
    response = await client.get(f"{BASE}/{plan.id}/deletion-preview", headers=headers)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data.pop("blockers") == []
    return data


async def remove(client, headers, plan):
    response = await client.delete(f"{BASE}/{plan.id}?remove_earned_entries=true", headers=headers)
    assert response.status_code == 204, response.text


async def entries(db):
    return set(await db.scalars(select(PatientEarnedEntry.id)))


async def test_empty_plan_preview(client, auth_headers, db_session, draft):
    plan, _ = draft
    empty = TreatmentPlan(
        clinic_id=plan.clinic_id,
        patient_id=plan.patient_id,
        created_by=plan.created_by,
        plan_number=str(uuid4()),
    )
    db_session.add(empty)
    await db_session.commit()
    assert await preview(client, auth_headers, empty) == {
        "count": 0,
        "total": "0.00",
        "protected_count": 0,
        "removable_count": 0,
        "removable_total": "0.00",
        "has_unlinked_invoices": False,
    }


async def test_preview_and_delete_require_write_and_same_clinic(
    client, auth_headers, db_session, draft
):
    plan, _ = draft
    other = Clinic(name="Other", tax_id="B00000000", address={})
    db_session.add(other)
    await db_session.flush()
    db_session.add(ClinicMembership(clinic_id=other.id, user_id=plan.created_by, role="admin"))
    await db_session.commit()
    for method, path in (("GET", "/deletion-preview"), ("DELETE", "?remove_earned_entries=true")):
        response = await client.request(
            method, f"{BASE}/{plan.id}{path}", headers=auth_headers, params={"clinic_id": other.id}
        )
        assert response.status_code == 404
    membership = await db_session.scalar(
        select(ClinicMembership).where(ClinicMembership.clinic_id == plan.clinic_id)
    )
    membership.role = "hygienist"
    await db_session.commit()
    for method, path in (("GET", "/deletion-preview"), ("DELETE", "?remove_earned_entries=true")):
        response = await client.request(
            method,
            f"{BASE}/{plan.id}{path}",
            headers=auth_headers,
            params={"clinic_id": plan.clinic_id},
        )
        assert response.status_code == 403
    assert len(await entries(db_session)) == 2


async def test_default_preserves_earned_entries(client, auth_headers, db_session, draft):
    plan, _ = draft
    before = await entries(db_session)
    assert len(before) == 2
    response = await client.delete(f"{BASE}/{plan.id}", headers=auth_headers)
    assert response.status_code == 204
    assert await entries(db_session) == before
    assert (
        await client.get(f"{BASE}/{plan.id}/deletion-preview", headers=auth_headers)
    ).status_code == 404


async def test_remove_and_rebuild_preserves_payment(
    client, auth_headers, db_session, draft, test_patient
):
    plan, item = draft
    payment = Payment(
        clinic_id=plan.clinic_id,
        patient_id=plan.patient_id,
        amount=50,
        currency="EUR",
        method="cash",
        payment_date=date.today(),
        recorded_by=plan.created_by,
        allocations=[
            PaymentAllocation(
                clinic_id=plan.clinic_id,
                amount=50,
                target_type="on_account",
                created_by=plan.created_by,
            )
        ],
    )
    db_session.add(payment)
    await db_session.commit()
    assert await preview(client, auth_headers, plan) == {
        "count": 2,
        "total": "200.00",
        "protected_count": 0,
        "removable_count": 2,
        "removable_total": "200.00",
        "has_unlinked_invoices": False,
    }
    await remove(client, auth_headers, plan)
    assert not await entries(db_session)
    await make_plan(db_session, test_patient, plan.created_by, item.treatment.catalog_item)
    ledger = await LedgerService.get_patient_ledger(
        db_session, plan.clinic_id, plan.patient_id, "EUR"
    )
    assert len(await entries(db_session)) == 2
    assert ledger.total_earned == Decimal("200.00")
    assert ledger.total_paid == ledger.on_account_balance == Decimal("50.00")
    assert ledger.clinic_receivable == Decimal("150.00")


@pytest.mark.parametrize("status", ["draft", "issued", "partial", "paid"])
async def test_partial_invoice_protects_all_sessions(
    client, auth_headers, db_session, draft, status
):
    plan, item = draft
    await invoice(db_session, plan, item, status=status)
    await invoice(db_session, plan, item, status=status)
    before = await entries(db_session)
    assert await preview(client, auth_headers, plan) == {
        "count": 2,
        "total": "200.00",
        "protected_count": 2,
        "removable_count": 0,
        "removable_total": "0.00",
        "has_unlinked_invoices": False,
    }
    await remove(client, auth_headers, plan)
    assert await entries(db_session) == before


@pytest.mark.parametrize("status", ["cancelled", "voided"])
async def test_cancelled_invoice_does_not_protect(client, auth_headers, db_session, draft, status):
    plan, item = draft
    await invoice(db_session, plan, item, status=status)
    assert (await preview(client, auth_headers, plan))["protected_count"] == 0
    await remove(client, auth_headers, plan)
    assert not await entries(db_session)


async def test_manual_invoice_warns_but_allows_removal(client, auth_headers, db_session, draft):
    plan, item = draft
    await invoice(db_session, plan, item, linked=False)
    data = await preview(client, auth_headers, plan)
    assert data["has_unlinked_invoices"] and data["removable_count"] == 2
    await remove(client, auth_headers, plan)
    assert not await entries(db_session)


async def test_invoice_after_preview_is_rechecked(client, auth_headers, db_session, draft):
    plan, item = draft
    assert (await preview(client, auth_headers, plan))["removable_count"] == 2
    before = await entries(db_session)
    await invoice(db_session, plan, item)
    await remove(client, auth_headers, plan)
    assert await entries(db_session) == before


async def test_scope_and_mixed_protection(client, auth_headers, db_session, draft, test_patient):
    plan, item = draft
    _, other_item = await make_plan(
        db_session, test_patient, plan.created_by, item.treatment.catalog_item
    )
    await invoice(db_session, plan, item)
    other_item.treatment_plan = plan
    # A NULL-session balance belongs to a performed treatment. Planned orphans
    # trigger the existing odontogram cleanup for NULL-session rows.
    other_item.treatment.status = "performed"
    await db_session.flush()
    await make_plan(db_session, test_patient, plan.created_by, item.treatment.catalog_item)
    clinic = Clinic(name="Other", tax_id="B00000000", address={})
    db_session.add(clinic)
    await db_session.flush()
    patients = [
        Patient(clinic_id=c, first_name="Test", last_name="Other")
        for c in (plan.clinic_id, clinic.id)
    ]
    db_session.add_all(patients)
    await db_session.flush()
    for patient in patients:
        await invoice(db_session, plan, other_item, patient=patient)
        await invoice(db_session, plan, other_item, patient=patient, linked=False)
        db_session.add(
            PatientEarnedEntry(
                clinic_id=patient.clinic_id,
                patient_id=patient.id,
                treatment_id=other_item.treatment_id,
                source_session_id=uuid4(),
                amount=10,
                performed_at=datetime.now(UTC),
                source_event="test",
            )
        )
    for session_id in (None, other_item.sessions[-1].id, uuid4()):
        db_session.add(
            PatientEarnedEntry(
                clinic_id=plan.clinic_id,
                patient_id=plan.patient_id,
                treatment_id=other_item.treatment_id,
                source_session_id=session_id,
                amount=10,
                performed_at=datetime.now(UTC),
                source_event="test",
            )
        )
    await db_session.commit()
    before = await entries(db_session)
    removable = set(
        await db_session.scalars(
            select(PatientEarnedEntry.id).where(
                PatientEarnedEntry.source_session_id.in_([s.id for s in other_item.sessions[:2]])
            )
        )
    )
    db_session.expire(plan, ["items"])
    assert await preview(client, auth_headers, plan) == {
        "count": 4,
        "total": "400.00",
        "protected_count": 2,
        "removable_count": 2,
        "removable_total": "200.00",
        "has_unlinked_invoices": False,
    }
    await remove(client, auth_headers, plan)
    after = await entries(db_session)
    assert len(removable) == 2
    assert after == before - removable


async def test_deletion_rolls_back_with_handler_failure(db_session, draft):
    plan, _ = draft
    before = await entries(db_session)
    clinic_id, plan_id, user_id = plan.clinic_id, plan.id, plan.created_by

    async def fail(data, *, db):
        raise RuntimeError("Simulated subscriber failure")

    event_bus.subscribe(EventType.TREATMENT_PLAN_PLAN_DELETED, fail)
    try:
        with pytest.raises(RuntimeError, match="Simulated subscriber failure"):
            await TreatmentPlanService.delete(
                db_session, clinic_id, plan_id, user_id, remove_earned_entries=True
            )
        await db_session.rollback()
    finally:
        event_bus.unsubscribe(EventType.TREATMENT_PLAN_PLAN_DELETED, fail)
    assert await entries(db_session) == before
    assert await TreatmentPlanService.get(db_session, clinic_id, plan_id) is not None
