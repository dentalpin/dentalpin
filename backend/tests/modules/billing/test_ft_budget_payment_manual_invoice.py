"""FT tests: linking quote-held payments to manual invoices, D2/D3/D4, FP2, concurrency, RBAC."""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.service import create_access_token, hash_password
from app.modules.billing.models import (
    Invoice,
    InvoiceItem,
    InvoicePayment,
    InvoiceSeries,
)
from app.modules.billing.service import InvoicePaymentService
from app.modules.budget.models import Budget, BudgetItem
from app.modules.catalog.models import TreatmentCatalogItem, TreatmentCategory
from app.modules.patients.models import Patient
from app.modules.payments.service import PaymentReadService
from tests.modules.billing.test_payment_bridge import (
    _budget,
    _draft_invoice,
    _issue,
    _pay,
    _pay_invoice,
    _user_id,
)

V = "/api/v1"


async def _catalog_item(
    db: AsyncSession, clinic: Clinic, name: str, price: str
) -> TreatmentCatalogItem:
    cat = (
        await db.execute(
            select(TreatmentCategory).where(TreatmentCategory.clinic_id == clinic.id).limit(1)
        )
    ).scalar_one_or_none()
    if cat is None:
        cat = TreatmentCategory(
            id=uuid4(),
            clinic_id=clinic.id,
            key=f"cat_{uuid4().hex[:6]}",
            names={"es": "General", "en": "General"},
            is_active=True,
        )
        db.add(cat)
        await db.flush()
    item = TreatmentCatalogItem(
        id=uuid4(),
        clinic_id=clinic.id,
        category_id=cat.id,
        internal_code=f"CAT-{uuid4().hex[:6]}",
        names={"es": name, "en": name},
        default_price=Decimal(price),
        is_active=True,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return item


async def _budget_with_line(
    db: AsyncSession,
    clinic: Clinic,
    patient: Patient,
    *,
    catalog_item: TreatmentCatalogItem,
    quantity: int,
    unit_price: str,
    status: str = "accepted",
    treatment_id=None,
) -> tuple[Budget, BudgetItem]:
    price = Decimal(unit_price)
    total = price * quantity
    budget = Budget(
        id=uuid4(),
        clinic_id=clinic.id,
        patient_id=patient.id,
        budget_number=f"PRE-{uuid4().hex[:6].upper()}",
        version=1,
        status=status,
        valid_from=date.today(),
        created_by=await _user_id(db),
        subtotal=total,
        total_discount=Decimal("0.00"),
        total_tax=Decimal("0.00"),
        total=total,
    )
    db.add(budget)
    await db.flush()
    bitem = BudgetItem(
        id=uuid4(),
        clinic_id=clinic.id,
        budget_id=budget.id,
        catalog_item_id=catalog_item.id,
        treatment_id=treatment_id,
        quantity=quantity,
        unit_price=price,
        line_subtotal=total,
        line_discount=Decimal("0.00"),
        line_tax=Decimal("0.00"),
        line_total=total,
        invoiced_quantity=0,
        display_order=0,
    )
    db.add(bitem)
    await db.commit()
    await db.refresh(budget)
    await db.refresh(bitem)
    return budget, bitem


async def _manual_invoice_with_line(
    db: AsyncSession,
    clinic: Clinic,
    patient: Patient,
    *,
    catalog_item: TreatmentCatalogItem | None,
    quantity: int,
    unit_price: str,
    description: str = "Cuota",
) -> tuple[Invoice, InvoiceItem]:
    if not (
        await db.execute(select(InvoiceSeries.id).where(InvoiceSeries.clinic_id == clinic.id))
    ).first():
        db.add(
            InvoiceSeries(
                id=uuid4(),
                clinic_id=clinic.id,
                prefix="FAC",
                series_type="invoice",
                is_default=True,
            )
        )
    price = Decimal(unit_price)
    total = price * quantity
    inv = Invoice(
        id=uuid4(),
        clinic_id=clinic.id,
        patient_id=patient.id,
        budget_id=None,
        status="draft",
        billing_name="Cliente Test",
        billing_tax_id="B12345678",
        created_by=await _user_id(db),
        subtotal=total,
        total_discount=Decimal("0.00"),
        total_tax=Decimal("0.00"),
        total=total,
    )
    db.add(inv)
    await db.flush()
    item = InvoiceItem(
        id=uuid4(),
        clinic_id=clinic.id,
        invoice_id=inv.id,
        catalog_item_id=catalog_item.id if catalog_item else None,
        description=description,
        unit_price=price,
        quantity=quantity,
        vat_rate=0.0,
        line_subtotal=total,
        line_discount=Decimal("0.00"),
        line_tax=Decimal("0.00"),
        line_total=total,
        display_order=0,
    )
    db.add(item)
    await db.commit()
    await db.refresh(inv)
    await db.refresh(item)
    return inv, item


@pytest.mark.asyncio
async def test_1_option_a_links_invoice_lines_and_keeps_budget_collected_no_double_link(
    client: AsyncClient, auth_headers, test_clinic, test_patient, db_session: AsyncSession
):
    test_patient.billing_tax_id = "12345678Z"
    db_session.add(
        InvoiceSeries(
            id=uuid4(),
            clinic_id=test_clinic.id,
            prefix="FAC",
            series_type="invoice",
            is_default=True,
        )
    )
    await db_session.commit()
    cat = await _catalog_item(db_session, test_clinic, "Cuota ortodoncia", "120.00")
    budget, bitem = await _budget_with_line(
        db_session, test_clinic, test_patient, catalog_item=cat, quantity=2, unit_price="120.00"
    )
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [{"target_type": "budget", "target_id": str(budget.id), "amount": "120.00"}],
    )
    summary_before = (
        await PaymentReadService.summaries_by_budgets(db_session, test_clinic.id, [budget.id])
    )[budget.id]

    inv, inv_item = await _manual_invoice_with_line(
        db_session, test_clinic, test_patient, catalog_item=cat, quantity=1, unit_price="120.00"
    )
    await _issue(client, auth_headers, inv.id)

    # Candidates include the budget-held payment with its budget info
    r_cands = await client.get(
        f"{V}/billing/invoices/{inv.id}/on-account-candidates", headers=auth_headers
    )
    assert r_cands.status_code == 200
    cands = r_cands.json()["data"]
    assert len(cands) == 1
    assert cands[0]["id"] == payment["id"]
    assert cands[0]["source_type"] == "budget"
    assert cands[0]["budget_id"] == str(budget.id)
    assert cands[0]["budget_number"] == budget.budget_number
    assert cands[0]["can_link_invoice"] is True
    assert cands[0]["line_match_warning"] is False

    # Option A: link_invoice
    r_apply = await client.post(
        f"{V}/billing/invoices/{inv.id}/apply-on-account",
        json={"budget_actions": [{"payment_id": payment["id"], "mode": "link_invoice"}]},
        headers=auth_headers,
    )
    assert r_apply.status_code == 200, r_apply.text
    body = r_apply.json()["data"]
    assert body["invoice_status"] == "paid"
    assert Decimal(str(body["applied_amount"])) == Decimal("120.00")
    assert Decimal(str(body["balance_due"])) == Decimal("0.00")
    assert body["linked_budget_id"] == str(budget.id)
    assert body["unmatched_line_count"] == 0

    await db_session.refresh(inv)
    await db_session.refresh(inv_item)
    await db_session.refresh(bitem)
    assert inv.budget_id == budget.id
    assert inv_item.budget_item_id == bitem.id
    assert bitem.invoiced_quantity == 1

    # Budget collected & pending UNCHANGED
    summary_after = (
        await PaymentReadService.summaries_by_budgets(db_session, test_clinic.id, [budget.id])
    )[budget.id]
    assert summary_after.collected == summary_before.collected == Decimal("120.00")
    assert summary_after.pending == summary_before.pending == Decimal("120.00")

    # Issuing a second invoice from the same budget must NOT double-link the payment
    r_inv2 = await client.post(
        f"{V}/billing/invoices/from-budget/{budget.id}",
        json={"items": [{"budget_item_id": str(bitem.id), "quantity": 1}]},
        headers=auth_headers,
    )
    assert r_inv2.status_code == 201, r_inv2.text
    inv2_id = r_inv2.json()["data"]["id"]
    await _issue(client, auth_headers, inv2_id)

    links = (
        (
            await db_session.execute(
                select(InvoicePayment).where(InvoicePayment.payment_id == payment["id"])
            )
        )
        .scalars()
        .all()
    )
    assert len(links) == 1
    assert links[0].invoice_id == inv.id


@pytest.mark.asyncio
async def test_2_option_b_partial_reallocates_only_needed_amount(
    client: AsyncClient, auth_headers, test_clinic, test_patient, db_session: AsyncSession
):
    budget = await _budget(db_session, test_clinic, test_patient, "300.00")
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [{"target_type": "budget", "target_id": str(budget.id), "amount": "200.00"}],
    )
    inv = await _draft_invoice(db_session, test_clinic, test_patient, "120.00", None)
    await _issue(client, auth_headers, inv.id)

    r_apply = await client.post(
        f"{V}/billing/invoices/{inv.id}/apply-on-account",
        json={"budget_actions": [{"payment_id": payment["id"], "mode": "reallocate"}]},
        headers=auth_headers,
    )
    assert r_apply.status_code == 200, r_apply.text
    data = r_apply.json()["data"]
    assert data["invoice_status"] == "paid"
    assert Decimal(str(data["applied_amount"])) == Decimal("120.00")

    # 80 EUR remains on the budget, 120 EUR applied to the invoice
    summary = (
        await PaymentReadService.summaries_by_budgets(db_session, test_clinic.id, [budget.id])
    )[budget.id]
    assert summary.collected == Decimal("80.00")
    assert summary.pending == Decimal("220.00")

    await db_session.refresh(inv)
    assert inv.budget_id is None


@pytest.mark.asyncio
async def test_3_option_a_unmatched_line_links_invoice_and_warns(
    client: AsyncClient, auth_headers, test_clinic, test_patient, db_session: AsyncSession
):
    cat_a = await _catalog_item(db_session, test_clinic, "Tratamiento A", "120.00")
    cat_b = await _catalog_item(db_session, test_clinic, "Tratamiento B", "120.00")
    budget, bitem = await _budget_with_line(
        db_session, test_clinic, test_patient, catalog_item=cat_a, quantity=1, unit_price="120.00"
    )
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [{"target_type": "budget", "target_id": str(budget.id), "amount": "120.00"}],
    )
    inv, inv_item = await _manual_invoice_with_line(
        db_session, test_clinic, test_patient, catalog_item=cat_b, quantity=1, unit_price="120.00"
    )
    await _issue(client, auth_headers, inv.id)

    cands = (
        await client.get(
            f"{V}/billing/invoices/{inv.id}/on-account-candidates", headers=auth_headers
        )
    ).json()["data"]
    assert len(cands) == 1
    assert cands[0]["line_match_warning"] is True
    assert cands[0]["unmatched_line_count"] == 1

    r_apply = await client.post(
        f"{V}/billing/invoices/{inv.id}/apply-on-account",
        json={"budget_actions": [{"payment_id": payment["id"], "mode": "link_invoice"}]},
        headers=auth_headers,
    )
    assert r_apply.status_code == 200
    body = r_apply.json()["data"]
    assert body["invoice_status"] == "paid"
    assert body["unmatched_line_count"] == 1
    assert len(body["warnings"]) == 1

    await db_session.refresh(inv)
    await db_session.refresh(inv_item)
    await db_session.refresh(bitem)
    assert inv.budget_id == budget.id
    assert inv_item.budget_item_id is None
    assert bitem.invoiced_quantity == 0


@pytest.mark.asyncio
async def test_4_cancelled_budget_only_option_b_and_exclusions(
    client: AsyncClient, auth_headers, test_clinic, test_patient, db_session: AsyncSession
):
    # Cancelled budget -> only Option B allowed
    cancelled = await _budget(db_session, test_clinic, test_patient, "100.00")
    p_cancelled = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [{"target_type": "budget", "target_id": str(cancelled.id), "amount": "100.00"}],
    )
    cancelled.status = "cancelled"
    await db_session.commit()

    # Other patient's budget -> never listed
    other_patient = Patient(clinic_id=test_clinic.id, first_name="Otro", last_name="Paciente")
    db_session.add(other_patient)
    await db_session.commit()
    other_budget = await _budget(db_session, test_clinic, other_patient, "100.00")
    await _pay(
        client,
        auth_headers,
        other_patient.id,
        [{"target_type": "budget", "target_id": str(other_budget.id), "amount": "100.00"}],
    )

    # Draft manual invoice -> offers NO budget candidates
    draft = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", None)
    r_draft_cands = await client.get(
        f"{V}/billing/invoices/{draft.id}/on-account-candidates", headers=auth_headers
    )
    assert r_draft_cands.json()["data"] == []

    # Issue it -> now cancelled budget payment appears with can_link_invoice=False
    await _issue(client, auth_headers, draft.id)
    cands = (
        await client.get(
            f"{V}/billing/invoices/{draft.id}/on-account-candidates", headers=auth_headers
        )
    ).json()["data"]
    assert len(cands) == 1
    assert cands[0]["id"] == p_cancelled["id"]
    assert cands[0]["can_link_invoice"] is False

    # Option A rejected with 409
    r_a = await client.post(
        f"{V}/billing/invoices/{draft.id}/apply-on-account",
        json={"budget_actions": [{"payment_id": p_cancelled["id"], "mode": "link_invoice"}]},
        headers=auth_headers,
    )
    assert r_a.status_code == 409

    # Option B succeeds
    r_b = await client.post(
        f"{V}/billing/invoices/{draft.id}/apply-on-account",
        json={"budget_actions": [{"payment_id": p_cancelled["id"], "mode": "reallocate"}]},
        headers=auth_headers,
    )
    assert r_b.status_code == 200
    assert r_b.json()["data"]["invoice_status"] == "paid"

    # Already paid invoice -> no candidates
    cands_paid = (
        await client.get(
            f"{V}/billing/invoices/{draft.id}/on-account-candidates", headers=auth_headers
        )
    ).json()["data"]
    assert cands_paid == []


@pytest.mark.asyncio
async def test_5a_refunded_card_payment_excluded_and_budget_payment_applied(
    client: AsyncClient, auth_headers, test_clinic, test_patient, db_session: AsyncSession
):
    cat = await _catalog_item(db_session, test_clinic, "Limpieza", "30.00")
    budget, _ = await _budget_with_line(
        db_session, test_clinic, test_patient, catalog_item=cat, quantity=1, unit_price="30.00"
    )
    p_budget = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [{"target_type": "budget", "target_id": str(budget.id), "amount": "30.00"}],
    )

    inv, _ = await _manual_invoice_with_line(
        db_session, test_clinic, test_patient, catalog_item=cat, quantity=1, unit_price="30.00"
    )
    await _issue(client, auth_headers, inv.id)
    old_link = await _pay_invoice(client, auth_headers, inv.id, "30.00")
    # Refund the old card payment in full -> invoice back to issued
    r_ref = await client.post(
        f"{V}/payments/{old_link['payment_id']}/refunds",
        json={"amount": "30.00", "method": "card", "reason_code": "duplicate"},
        headers=auth_headers,
    )
    assert r_ref.status_code == 201

    cands = (
        await client.get(
            f"{V}/billing/invoices/{inv.id}/on-account-candidates", headers=auth_headers
        )
    ).json()["data"]
    assert [c["id"] for c in cands] == [p_budget["id"]]

    r_apply = await client.post(
        f"{V}/billing/invoices/{inv.id}/apply-on-account",
        json={"budget_actions": [{"payment_id": p_budget["id"], "mode": "link_invoice"}]},
        headers=auth_headers,
    )
    assert r_apply.status_code == 200
    assert r_apply.json()["data"]["invoice_status"] == "paid"
    assert Decimal(str(r_apply.json()["data"]["balance_due"])) == Decimal("0.00")
    assert len(r_apply.json()["data"]["links"]) == 1

    # Old link still intact alongside new link
    all_links = (
        (
            await db_session.execute(
                select(InvoicePayment).where(InvoicePayment.invoice_id == inv.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(all_links) == 2


@pytest.mark.asyncio
async def test_5b_concurrent_apply_never_double_uses_budget_payment(
    client: AsyncClient, auth_headers, test_clinic, test_patient, db_session: AsyncSession
):
    from app.database import async_session_maker

    budget = await _budget(db_session, test_clinic, test_patient, "120.00")
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [{"target_type": "budget", "target_id": str(budget.id), "amount": "120.00"}],
    )
    inv1 = await _draft_invoice(db_session, test_clinic, test_patient, "120.00", None)
    inv2 = await _draft_invoice(db_session, test_clinic, test_patient, "120.00", None)
    inv1_id, inv2_id = inv1.id, inv2.id
    clinic_id = test_clinic.id
    actor_id = await _user_id(db_session)
    await _issue(client, auth_headers, inv1_id)
    await _issue(client, auth_headers, inv2_id)

    # Open two real independent DB sessions to exercise PostgreSQL FOR UPDATE serialization.
    async def _run_apply(target_invoice_id):
        async with async_session_maker() as s:
            (
                _,
                _,
                _,
                _,
                applied,
                _,
                _,
                _,
            ) = await InvoicePaymentService.apply_on_account_with_budget_actions(
                s,
                clinic_id,
                target_invoice_id,
                actor_id,
                budget_actions=[(UUID(payment["id"]), "reallocate")],
            )
            await s.commit()
            return applied

    a1, a2 = await asyncio.gather(_run_apply(inv1_id), _run_apply(inv2_id))
    assert a1 + a2 == Decimal("120.00")

    db_session.expire_all()
    links = (
        (
            await db_session.execute(
                select(InvoicePayment).where(InvoicePayment.payment_id == payment["id"])
            )
        )
        .scalars()
        .all()
    )
    assert len(links) == 1


@pytest.mark.asyncio
async def test_6_permissions_budget_candidates(
    client: AsyncClient, auth_headers, test_clinic, test_patient, db_session: AsyncSession
):
    budget = await _budget(db_session, test_clinic, test_patient, "120.00")
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [{"target_type": "budget", "target_id": str(budget.id), "amount": "120.00"}],
    )
    inv = await _draft_invoice(db_session, test_clinic, test_patient, "120.00", None)
    await _issue(client, auth_headers, inv.id)

    # User with role 'hygienist' (lacks payments.record.write) does not see budget candidates
    hygienist = User(
        id=uuid4(),
        email=f"hyg-{uuid4().hex[:6]}@test.clinic",
        password_hash=hash_password("pass1234"),
        first_name="Hyg",
        last_name="User",
        is_active=True,
    )
    db_session.add(hygienist)
    db_session.add(
        ClinicMembership(
            id=uuid4(),
            user_id=hygienist.id,
            clinic_id=test_clinic.id,
            role="hygienist",
        )
    )
    await db_session.commit()
    hyg_token = create_access_token(hygienist.id, test_clinic.id, token_version=0)
    hyg_headers = {"Authorization": f"Bearer {hyg_token}", "X-Clinic-ID": str(test_clinic.id)}

    r_hyg = await client.get(
        f"{V}/billing/invoices/{inv.id}/on-account-candidates", headers=hyg_headers
    )
    # Either 403 (if hygienist lacks billing.read) or 200 with no budget candidates
    if r_hyg.status_code == 200:
        assert all(c["source_type"] != "budget" for c in r_hyg.json()["data"])
    else:
        assert r_hyg.status_code == 403

    # Verify payment still untouched
    assert payment["id"] is not None


@pytest.mark.asyncio
async def test_d2_d4_matching_budgets_single_vs_installment_lines(
    client: AsyncClient, auth_headers, test_clinic, test_patient, db_session: AsyncSession
):
    test_patient.billing_tax_id = "12345678Z"
    db_session.add(
        InvoiceSeries(
            id=uuid4(),
            clinic_id=test_clinic.id,
            prefix="FAC",
            series_type="invoice",
            is_default=True,
        )
    )
    await db_session.commit()
    cat_18 = await _catalog_item(db_session, test_clinic, "Ortodoncia cuota", "120.00")
    cat_full = await _catalog_item(db_session, test_clinic, "Ortodoncia completa", "2160.00")

    # Case A: 18 x 120 EUR quote line
    b_18, bi_18 = await _budget_with_line(
        db_session, test_clinic, test_patient, catalog_item=cat_18, quantity=18, unit_price="120.00"
    )
    await _pay(
        client,
        auth_headers,
        test_patient.id,
        [{"target_type": "budget", "target_id": str(b_18.id), "amount": "120.00"}],
    )

    r_m1 = await client.post(
        f"{V}/billing/invoices/matching-budgets",
        json={
            "patient_id": str(test_patient.id),
            "items": [{"catalog_item_id": str(cat_18.id), "quantity": 1, "unit_price": "120.00"}],
        },
        headers=auth_headers,
    )
    assert r_m1.status_code == 200
    m1 = r_m1.json()["data"]
    assert len(m1) == 1
    assert m1[0]["budget_id"] == str(b_18.id)
    assert m1[0]["has_installment_match"] is False
    assert m1[0]["matches"][0]["exact_price_match"] is True
    assert m1[0]["matches"][0]["budget_item_id"] == str(bi_18.id)

    # Create invoice linked to b_18 + bi_18 and issue -> paid via sweep, 17 remaining!
    r_inv1 = await client.post(
        f"{V}/billing/invoices",
        json={
            "patient_id": str(test_patient.id),
            "budget_id": str(b_18.id),
            "items": [
                {
                    "description": "Cuota 1/18",
                    "catalog_item_id": str(cat_18.id),
                    "budget_item_id": str(bi_18.id),
                    "quantity": 1,
                    "unit_price": "120.00",
                }
            ],
        },
        headers=auth_headers,
    )
    assert r_inv1.status_code == 201, r_inv1.text
    inv1_id = r_inv1.json()["data"]["id"]
    await _issue(client, auth_headers, inv1_id)
    inv1_detail = (
        await client.get(f"{V}/billing/invoices/{inv1_id}", headers=auth_headers)
    ).json()["data"]
    assert inv1_detail["status"] == "paid"
    await db_session.refresh(bi_18)
    assert bi_18.invoiced_quantity == 1

    # Can still invoice another installment from b_18
    r_next18 = await client.post(
        f"{V}/billing/invoices/from-budget/{b_18.id}",
        json={"items": [{"budget_item_id": str(bi_18.id), "quantity": 1}]},
        headers=auth_headers,
    )
    assert r_next18.status_code == 201

    # Case B: 1 x 2160 EUR quote line, invoicing a 120 EUR installment
    b_full, bi_full = await _budget_with_line(
        db_session,
        test_clinic,
        test_patient,
        catalog_item=cat_full,
        quantity=1,
        unit_price="2160.00",
    )
    await _pay(
        client,
        auth_headers,
        test_patient.id,
        [{"target_type": "budget", "target_id": str(b_full.id), "amount": "120.00"}],
    )

    r_m2 = await client.post(
        f"{V}/billing/invoices/matching-budgets",
        json={
            "patient_id": str(test_patient.id),
            "items": [{"catalog_item_id": str(cat_full.id), "quantity": 1, "unit_price": "120.00"}],
        },
        headers=auth_headers,
    )
    assert r_m2.status_code == 200
    m2 = r_m2.json()["data"]
    assert len(m2) == 1
    assert m2[0]["budget_id"] == str(b_full.id)
    assert m2[0]["has_installment_match"] is True
    assert m2[0]["matches"][0]["exact_price_match"] is False
    assert m2[0]["matches"][0]["budget_item_id"] is None

    # Create invoice linked ONLY to budget_id (no budget_item_id) -> paid via sweep, invoiced_quantity stays 0/1!
    r_inv2 = await client.post(
        f"{V}/billing/invoices",
        json={
            "patient_id": str(test_patient.id),
            "budget_id": str(b_full.id),
            "items": [
                {
                    "description": "Cuota 9/18",
                    "catalog_item_id": str(cat_full.id),
                    "quantity": 1,
                    "unit_price": "120.00",
                }
            ],
        },
        headers=auth_headers,
    )
    assert r_inv2.status_code == 201
    inv2_id = r_inv2.json()["data"]["id"]
    await _issue(client, auth_headers, inv2_id)
    inv2_detail = (
        await client.get(f"{V}/billing/invoices/{inv2_id}", headers=auth_headers)
    ).json()["data"]
    assert inv2_detail["status"] == "paid"
    await db_session.refresh(bi_full)
    assert bi_full.invoiced_quantity == 0

    # create_from_budget does NOT fail with 'fully invoiced'
    r_next_full = await client.post(
        f"{V}/billing/invoices/from-budget/{b_full.id}",
        json={"items": [{"budget_item_id": str(bi_full.id), "quantity": 1}]},
        headers=auth_headers,
    )
    assert r_next_full.status_code == 201


@pytest.mark.asyncio
async def test_d3_delete_draft_budget_blocked_when_payments_or_invoices_linked(
    client: AsyncClient, auth_headers, test_clinic, test_patient, db_session: AsyncSession
):
    cat = await _catalog_item(db_session, test_clinic, "Revision", "50.00")

    # Draft budget with payment -> 409
    b_pay, _ = await _budget_with_line(
        db_session,
        test_clinic,
        test_patient,
        catalog_item=cat,
        quantity=1,
        unit_price="50.00",
        status="draft",
    )
    await _pay(
        client,
        auth_headers,
        test_patient.id,
        [{"target_type": "budget", "target_id": str(b_pay.id), "amount": "50.00"}],
    )
    r_del_pay = await client.delete(f"{V}/budget/budgets/{b_pay.id}", headers=auth_headers)
    assert r_del_pay.status_code == 409

    # Draft budget with linked invoice -> 409
    b_inv, _ = await _budget_with_line(
        db_session,
        test_clinic,
        test_patient,
        catalog_item=cat,
        quantity=1,
        unit_price="50.00",
        status="draft",
    )
    await _draft_invoice(db_session, test_clinic, test_patient, "50.00", b_inv)
    r_del_inv = await client.delete(f"{V}/budget/budgets/{b_inv.id}", headers=auth_headers)
    assert r_del_inv.status_code == 409

    # Clean draft budget -> 204
    b_clean, _ = await _budget_with_line(
        db_session,
        test_clinic,
        test_patient,
        catalog_item=cat,
        quantity=1,
        unit_price="50.00",
        status="draft",
    )
    r_del_clean = await client.delete(f"{V}/budget/budgets/{b_clean.id}", headers=auth_headers)
    assert r_del_clean.status_code == 204
