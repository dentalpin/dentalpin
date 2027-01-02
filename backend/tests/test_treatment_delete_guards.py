"""Guards on ``DELETE /api/v1/odontogram/treatments/{id}`` (#1840).

Deleting a treatment directly from the odontogram must be refused (409) when
the treatment is still referenced by a live treatment plan, a live budget
line (via ``BudgetItem.treatment_id`` or ``Treatment.budget_item_id``), an
invoice, or a session earned entry. Unlinked treatments (including standalone
performed ones whose NULL-session earned entry is unbooked transactionally)
remain deletable.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership
from app.modules.billing.models import Invoice, InvoiceItem
from app.modules.budget.models import Budget, BudgetItem
from app.modules.catalog.models import (
    TreatmentCatalogItem,
    TreatmentCategory,
    TreatmentOdontogramMapping,
    VatType,
)
from app.modules.payments.models import PatientEarnedEntry

PLANS = "/api/v1/treatment_plan/treatment-plans"
BUDGETS = "/api/v1/budget/budgets"


@pytest.fixture
async def setup(
    db_session: AsyncSession, auth_headers: dict[str, str], client: AsyncClient
) -> dict:
    me = await client.get("/api/v1/auth/me", headers=auth_headers)
    user_id = me.json()["data"]["user"]["id"]
    clinic = Clinic(
        id=uuid4(),
        name="Delete Guard Clinic",
        tax_id="B18401840",
        address={"street": "a", "city": "b"},
        settings={"slot_duration_min": 15},
    )
    db_session.add(clinic)
    await db_session.flush()
    db_session.add(
        ClinicMembership(
            id=uuid4(),
            user_id=user_id,
            clinic_id=clinic.id,
            role="admin",
            is_professional=True,
        )
    )
    vat = VatType(clinic_id=clinic.id, names={"es": "Exento"}, rate=0.0, is_default=True)
    db_session.add(vat)
    await db_session.flush()
    category = TreatmentCategory(clinic_id=clinic.id, key="rest", names={"es": "R"}, is_system=True)
    db_session.add(category)
    await db_session.flush()
    crown = TreatmentCatalogItem(
        clinic_id=clinic.id,
        category_id=category.id,
        internal_code="CRN",
        names={"es": "Corona"},
        default_price=Decimal("400.00"),
        pricing_strategy="per_tooth",
        treatment_scope="tooth",
        vat_type_id=vat.id,
    )
    db_session.add(crown)
    await db_session.flush()
    db_session.add(
        TreatmentOdontogramMapping(
            clinic_id=clinic.id,
            catalog_item_id=crown.id,
            odontogram_treatment_type="crown",
            clinical_category="protesis",
            visualization_rules=[],
            visualization_config={},
        )
    )
    await db_session.commit()

    r = await client.post(
        "/api/v1/patients",
        headers=auth_headers,
        json={"first_name": "Luis", "last_name": "Gomez"},
    )
    assert r.status_code == 201, r.text
    return {
        "clinic_id": clinic.id,
        "user_id": UUID(user_id),
        "patient_id": r.json()["data"]["id"],
        "crown_id": str(crown.id),
    }


async def _sync(db_session: AsyncSession) -> None:
    await db_session.commit()
    db_session.expire_all()


async def _create_planned_treatment(
    client: AsyncClient,
    headers: dict[str, str],
    setup: dict,
    tooth: int = 16,
    *,
    budget_item_id: str | None = None,
) -> str:
    payload: dict = {
        "catalog_item_id": setup["crown_id"],
        "tooth_numbers": [tooth],
        "status": "planned",
    }
    if budget_item_id is not None:
        payload["budget_item_id"] = budget_item_id
    r = await client.post(
        f"/api/v1/odontogram/patients/{setup['patient_id']}/treatments",
        headers=headers,
        json=payload,
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]["id"]


@pytest.mark.asyncio
async def test_delete_refused_when_treatment_in_draft_plan(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    tid = await _create_planned_treatment(client, auth_headers, setup, tooth=16)

    plan_r = await client.post(
        PLANS, headers=auth_headers, json={"patient_id": setup["patient_id"]}
    )
    assert plan_r.status_code == 201, plan_r.text
    plan_id = plan_r.json()["data"]["id"]
    await _sync(db_session)

    item_r = await client.post(
        f"{PLANS}/{plan_id}/items", headers=auth_headers, json={"treatment_id": tid}
    )
    assert item_r.status_code == 201, item_r.text
    item_id = item_r.json()["data"]["id"]
    await _sync(db_session)

    # Direct delete from odontogram must be refused with 409.
    del_r = await client.delete(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert del_r.status_code == 409, del_r.text

    # Treatment must still exist (rollback preserved it).
    get_r = await client.get(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert get_r.status_code == 200, get_r.text

    # Removing the plan item first still works and cleans up the planned treatment.
    rm_r = await client.delete(f"{PLANS}/{plan_id}/items/{item_id}", headers=auth_headers)
    assert rm_r.status_code == 204, rm_r.text
    get_after = await client.get(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert get_after.status_code == 404


@pytest.mark.asyncio
async def test_delete_refused_when_treatment_in_accepted_plan_and_performed(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    """Reproduces issue #1840 steps 1-4."""
    tid = await _create_planned_treatment(client, auth_headers, setup, tooth=26)

    plan_r = await client.post(
        PLANS, headers=auth_headers, json={"patient_id": setup["patient_id"]}
    )
    assert plan_r.status_code == 201, plan_r.text
    plan_id = plan_r.json()["data"]["id"]
    await _sync(db_session)

    item_r = await client.post(
        f"{PLANS}/{plan_id}/items", headers=auth_headers, json={"treatment_id": tid}
    )
    assert item_r.status_code == 201, item_r.text
    await _sync(db_session)

    conf_r = await client.post(f"{PLANS}/{plan_id}/confirm", headers=auth_headers)
    assert conf_r.status_code == 200, conf_r.text
    budget_id = conf_r.json()["data"]["budget_id"]
    await _sync(db_session)

    send_r = await client.post(f"{BUDGETS}/{budget_id}/send", headers=auth_headers, json={})
    assert send_r.status_code == 200, send_r.text
    await _sync(db_session)

    acc_r = await client.post(
        f"{BUDGETS}/{budget_id}/accept",
        headers=auth_headers,
        json={"signature": {"signed_by_name": "Luis Gomez", "relationship_to_patient": "patient"}},
    )
    assert acc_r.status_code == 200, acc_r.text
    await _sync(db_session)

    perf_r = await client.patch(
        f"/api/v1/odontogram/treatments/{tid}/perform", headers=auth_headers, json={}
    )
    assert perf_r.status_code == 200, perf_r.text
    await _sync(db_session)

    earned_before = (
        (
            await db_session.execute(
                select(PatientEarnedEntry).where(PatientEarnedEntry.treatment_id == UUID(tid))
            )
        )
        .scalars()
        .all()
    )
    assert len(earned_before) == 1

    del_r = await client.delete(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert del_r.status_code == 409, del_r.text

    # Treatment and its earned entry must both survive untouched.
    get_r = await client.get(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert get_r.status_code == 200, get_r.text
    earned_after = (
        (
            await db_session.execute(
                select(PatientEarnedEntry).where(PatientEarnedEntry.treatment_id == UUID(tid))
            )
        )
        .scalars()
        .all()
    )
    assert len(earned_after) == 1


@pytest.mark.asyncio
async def test_delete_refused_when_linked_to_budget_item_by_treatment_id(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    tid = await _create_planned_treatment(client, auth_headers, setup, tooth=36)
    await _sync(db_session)

    # Standalone budget (no treatment plan) referencing the treatment.
    b_r = await client.post(
        BUDGETS,
        headers=auth_headers,
        json={
            "patient_id": setup["patient_id"],
            "items": [
                {
                    "catalog_item_id": setup["crown_id"],
                    "quantity": 1,
                    "tooth_number": 36,
                    "treatment_id": tid,
                }
            ],
        },
    )
    assert b_r.status_code == 201, b_r.text
    await _sync(db_session)

    del_r = await client.delete(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert del_r.status_code == 409, del_r.text

    get_r = await client.get(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert get_r.status_code == 200, get_r.text


@pytest.mark.asyncio
async def test_delete_refused_when_treatment_has_budget_item_id_column(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    tid = await _create_planned_treatment(
        client, auth_headers, setup, tooth=37, budget_item_id=str(uuid4())
    )
    await _sync(db_session)

    del_r = await client.delete(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert del_r.status_code == 409, del_r.text

    get_r = await client.get(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert get_r.status_code == 200, get_r.text


@pytest.mark.asyncio
async def test_delete_refused_when_treatment_has_session_earned_entry(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    tid = await _create_planned_treatment(client, auth_headers, setup, tooth=46)
    db_session.add(
        PatientEarnedEntry(
            clinic_id=setup["clinic_id"],
            patient_id=UUID(setup["patient_id"]),
            treatment_id=UUID(tid),
            source_session_id=uuid4(),
            amount=Decimal("200.00"),
            performed_at=datetime.now(UTC),
            source_event="treatment_plan.item_session_completed",
        )
    )
    await _sync(db_session)

    del_r = await client.delete(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert del_r.status_code == 409, del_r.text

    get_r = await client.get(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert get_r.status_code == 200, get_r.text


@pytest.mark.asyncio
async def test_delete_refused_when_treatment_covered_by_invoice(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    tid = await _create_planned_treatment(client, auth_headers, setup, tooth=47)
    # Even if the budget itself is terminal, an active invoice covering its
    # budget item must still block deleting the treatment.
    today = date.today()
    budget = Budget(
        clinic_id=setup["clinic_id"],
        patient_id=UUID(setup["patient_id"]),
        budget_number="PRES-2026-9991",
        status="cancelled",
        valid_from=today,
        valid_until=today + timedelta(days=30),
        created_by=setup["user_id"],
    )
    db_session.add(budget)
    await db_session.flush()
    b_item = BudgetItem(
        clinic_id=setup["clinic_id"],
        budget_id=budget.id,
        catalog_item_id=UUID(setup["crown_id"]),
        unit_price=Decimal("400.00"),
        quantity=1,
        line_subtotal=Decimal("400.00"),
        line_total=Decimal("400.00"),
        treatment_id=UUID(tid),
        invoiced_quantity=0,
    )
    db_session.add(b_item)
    await db_session.flush()
    invoice = Invoice(
        clinic_id=setup["clinic_id"],
        patient_id=UUID(setup["patient_id"]),
        budget_id=budget.id,
        status="issued",
        created_by=setup["user_id"],
    )
    db_session.add(invoice)
    await db_session.flush()
    db_session.add(
        InvoiceItem(
            clinic_id=setup["clinic_id"],
            invoice_id=invoice.id,
            budget_item_id=b_item.id,
            catalog_item_id=UUID(setup["crown_id"]),
            description="Corona",
            unit_price=Decimal("400.00"),
            quantity=1,
            line_subtotal=Decimal("400.00"),
            line_total=Decimal("400.00"),
        )
    )
    await _sync(db_session)

    del_r = await client.delete(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert del_r.status_code == 409, del_r.text

    get_r = await client.get(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert get_r.status_code == 200, get_r.text


@pytest.mark.asyncio
async def test_delete_allowed_for_unlinked_standalone_treatments(
    client: AsyncClient, auth_headers: dict, setup: dict, db_session: AsyncSession
) -> None:
    # Unlinked planned treatment.
    planned_tid = await _create_planned_treatment(client, auth_headers, setup, tooth=14)
    r1 = await client.delete(f"/api/v1/odontogram/treatments/{planned_tid}", headers=auth_headers)
    assert r1.status_code == 204, r1.text

    # Unlinked performed treatment (NULL-session earned row is unbooked in the same tx).
    perf_tid = await _create_planned_treatment(client, auth_headers, setup, tooth=15)
    perf_r = await client.patch(
        f"/api/v1/odontogram/treatments/{perf_tid}/perform", headers=auth_headers, json={}
    )
    assert perf_r.status_code == 200, perf_r.text
    r2 = await client.delete(f"/api/v1/odontogram/treatments/{perf_tid}", headers=auth_headers)
    assert r2.status_code == 204, r2.text
    earned = (
        (
            await db_session.execute(
                select(PatientEarnedEntry).where(PatientEarnedEntry.treatment_id == UUID(perf_tid))
            )
        )
        .scalars()
        .all()
    )
    assert earned == []
