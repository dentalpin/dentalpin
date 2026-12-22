"""Apply existing on-account payments to manual invoices (issue #1637).

Reception often collects money on the patient's Payments tab (allocated
``on_account``) and only afterwards creates and issues a manual invoice
(no budget). These tests cover candidate discovery, FIFO and explicit
application, partial and refunded payments, guard rails (409/404/403),
idempotency, and concurrent double-apply serialization via row locks.
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import settings
from app.core.auth.models import Clinic, ClinicMembership, User
from app.core.auth.service import create_access_token, hash_password
from app.modules.billing.models import InvoicePayment
from app.modules.billing.service import InvoicePaymentService, OnAccountApplyConflictError
from app.modules.patients.models import Patient
from app.modules.payments.models import Payment, PaymentAllocation

from .test_payment_bridge import _budget, _draft_invoice, _issue, _pay, _pay_invoice, _user_id

TODAY = date.today()


async def _pay_on_account(
    client: AsyncClient,
    headers: dict,
    patient_id: UUID,
    amount: str,
    *,
    payment_date: date | None = None,
    method: str = "card",
    reference: str | None = None,
) -> dict:
    body: dict = {
        "patient_id": str(patient_id),
        "amount": amount,
        "method": method,
        "payment_date": (payment_date or TODAY).isoformat(),
        "allocations": [{"target_type": "on_account", "amount": amount}],
    }
    if reference is not None:
        body["reference"] = reference
    r = await client.post("/api/v1/payments", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["data"]


async def _refund(client: AsyncClient, headers: dict, payment_id: str, amount: str) -> None:
    r = await client.post(
        f"/api/v1/payments/{payment_id}/refunds",
        json={"amount": amount, "method": "card", "reason_code": "overpaid"},
        headers=headers,
    )
    assert r.status_code == 201, r.text


async def _get_invoice(client: AsyncClient, headers: dict, invoice_id: UUID) -> dict:
    r = await client.get(f"/api/v1/billing/invoices/{invoice_id}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def _get_ledger(client: AsyncClient, headers: dict, patient_id: UUID) -> dict:
    r = await client.get(f"/api/v1/payments/patients/{patient_id}/ledger", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


@pytest.mark.asyncio
async def test_on_account_then_manual_invoice_apply_pays_without_touching_payment_or_ledger(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    payment = await _pay_on_account(
        client, auth_headers, test_patient.id, "120.00", method="card", reference="TPV-1001"
    )
    inv = await _draft_invoice(db_session, test_clinic, test_patient, "120.00", budget=None)
    await _issue(client, auth_headers, inv.id)

    ledger_before = await _get_ledger(client, auth_headers, test_patient.id)

    # Candidate is listed
    cand_resp = await client.get(
        f"/api/v1/billing/invoices/{inv.id}/on-account-candidates", headers=auth_headers
    )
    assert cand_resp.status_code == 200, cand_resp.text
    candidates = cand_resp.json()["data"]
    assert len(candidates) == 1
    assert candidates[0]["id"] == payment["id"]
    assert Decimal(str(candidates[0]["amount"])) == Decimal("120.00")
    assert Decimal(str(candidates[0]["available"])) == Decimal("120.00")
    assert candidates[0]["method"] == "card"
    assert candidates[0]["reference"] == "TPV-1001"

    # Apply with empty body (FIFO)
    apply_resp = await client.post(
        f"/api/v1/billing/invoices/{inv.id}/apply-on-account", json={}, headers=auth_headers
    )
    assert apply_resp.status_code == 200, apply_resp.text
    result = apply_resp.json()["data"]
    assert result["invoice_status"] == "paid"
    assert Decimal(str(result["total_paid"])) == Decimal("120.00")
    assert Decimal(str(result["balance_due"])) == Decimal("0.00")
    assert Decimal(str(result["applied_amount"])) == Decimal("120.00")
    assert len(result["links"]) == 1
    assert result["links"][0]["payment_id"] == payment["id"]
    assert Decimal(str(result["links"][0]["amount"])) == Decimal("120.00")
    assert Decimal(str(result["links"][0]["imputed_amount"])) == Decimal("120.00")

    # Invoice is now paid
    inv_data = await _get_invoice(client, auth_headers, inv.id)
    assert inv_data["status"] == "paid"
    assert Decimal(str(inv_data["total_paid"])) == Decimal("120.00")
    assert Decimal(str(inv_data["balance_due"])) == Decimal("0.00")

    # Payment row and its on_account allocation are untouched
    pay_row = await db_session.get(Payment, UUID(payment["id"]))
    assert pay_row is not None
    assert pay_row.amount == Decimal("120.00")
    allocs = (
        (
            await db_session.execute(
                select(PaymentAllocation).where(PaymentAllocation.payment_id == pay_row.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(allocs) == 1
    assert allocs[0].target_type == "on_account"
    assert allocs[0].amount == Decimal("120.00")

    # Patient ledger / balance is untouched (no duplicated money)
    ledger_after = await _get_ledger(client, auth_headers, test_patient.id)
    assert ledger_after["total_paid"] == ledger_before["total_paid"]
    assert ledger_after["total_earned"] == ledger_before["total_earned"]
    assert ledger_after["on_account_balance"] == ledger_before["on_account_balance"]
    assert ledger_after["patient_credit"] == ledger_before["patient_credit"]
    assert ledger_after["clinic_receivable"] == ledger_before["clinic_receivable"]


@pytest.mark.asyncio
async def test_partial_apply_and_explicit_amount_and_fifo_ordering(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    p_old = await _pay_on_account(
        client, auth_headers, test_patient.id, "40.00", payment_date=TODAY - timedelta(days=5)
    )
    p_new = await _pay_on_account(
        client, auth_headers, test_patient.id, "80.00", payment_date=TODAY - timedelta(days=1)
    )

    inv = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    await _issue(client, auth_headers, inv.id)

    # Candidates ordered FIFO (oldest payment_date first)
    cands = (
        await client.get(
            f"/api/v1/billing/invoices/{inv.id}/on-account-candidates", headers=auth_headers
        )
    ).json()["data"]
    assert [c["id"] for c in cands] == [p_old["id"], p_new["id"]]

    # Partial apply of explicit payment + amount (25 out of 40)
    r1 = await client.post(
        f"/api/v1/billing/invoices/{inv.id}/apply-on-account",
        json={"payment_id": p_old["id"], "amount": "25.00"},
        headers=auth_headers,
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()["data"]
    assert d1["invoice_status"] == "partial"
    assert Decimal(str(d1["total_paid"])) == Decimal("25.00")
    assert Decimal(str(d1["balance_due"])) == Decimal("75.00")
    assert Decimal(str(d1["applied_amount"])) == Decimal("25.00")

    # Remaining available on p_old is 15.00, p_new is still 80.00
    cands_after_1 = (
        await client.get(
            f"/api/v1/billing/invoices/{inv.id}/on-account-candidates", headers=auth_headers
        )
    ).json()["data"]
    assert [(c["id"], Decimal(str(c["available"]))) for c in cands_after_1] == [
        (p_old["id"], Decimal("15.00")),
        (p_new["id"], Decimal("80.00")),
    ]

    # Apply the rest FIFO (takes 15 from p_old + 60 from p_new = 75)
    r2 = await client.post(
        f"/api/v1/billing/invoices/{inv.id}/apply-on-account",
        json={},
        headers=auth_headers,
    )
    assert r2.status_code == 200, r2.text
    d2 = r2.json()["data"]
    assert d2["invoice_status"] == "paid"
    assert Decimal(str(d2["total_paid"])) == Decimal("100.00")
    assert Decimal(str(d2["balance_due"])) == Decimal("0.00")
    assert [(link["payment_id"], Decimal(str(link["amount"]))) for link in d2["links"]] == [
        (p_old["id"], Decimal("15.00")),
        (p_new["id"], Decimal("60.00")),
    ]

    # Second manual invoice sees only the 20.00 leftover on p_new (p_old is fully linked)
    inv2 = await _draft_invoice(db_session, test_clinic, test_patient, "50.00", budget=None)
    await _issue(client, auth_headers, inv2.id)
    cands_inv2 = (
        await client.get(
            f"/api/v1/billing/invoices/{inv2.id}/on-account-candidates", headers=auth_headers
        )
    ).json()["data"]
    assert [(c["id"], Decimal(str(c["available"]))) for c in cands_inv2] == [
        (p_new["id"], Decimal("20.00")),
    ]


@pytest.mark.asyncio
async def test_already_linked_payment_not_offered_and_idempotent_when_nothing_available(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    # Payment recorded directly from inv1 (creates on_account + link to inv1)
    inv1 = await _draft_invoice(db_session, test_clinic, test_patient, "90.00", budget=None)
    await _issue(client, auth_headers, inv1.id)
    link = await _pay_invoice(client, auth_headers, inv1.id, "90.00")

    # inv2 must NOT see that payment as available
    inv2 = await _draft_invoice(db_session, test_clinic, test_patient, "90.00", budget=None)
    await _issue(client, auth_headers, inv2.id)

    cands = (
        await client.get(
            f"/api/v1/billing/invoices/{inv2.id}/on-account-candidates", headers=auth_headers
        )
    ).json()["data"]
    assert cands == []

    # Re-running apply-on-account when nothing is available returns 200 with no links
    r = await client.post(
        f"/api/v1/billing/invoices/{inv2.id}/apply-on-account",
        json={"payment_id": link["payment_id"]},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["links"] == []
    assert data["invoice_status"] == "issued"
    assert Decimal(str(data["applied_amount"])) == Decimal("0.00")
    assert Decimal(str(data["balance_due"])) == Decimal("90.00")


@pytest.mark.asyncio
async def test_refunded_part_is_excluded_and_imputes_net(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    p_partial_ref = await _pay_on_account(client, auth_headers, test_patient.id, "100.00")
    await _refund(client, auth_headers, p_partial_ref["id"], "30.00")

    p_full_ref = await _pay_on_account(client, auth_headers, test_patient.id, "50.00")
    await _refund(client, auth_headers, p_full_ref["id"], "50.00")

    inv = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    await _issue(client, auth_headers, inv.id)

    # Only p_partial_ref is offered, with 70.00 net available; fully refunded payment excluded
    cands = (
        await client.get(
            f"/api/v1/billing/invoices/{inv.id}/on-account-candidates", headers=auth_headers
        )
    ).json()["data"]
    assert len(cands) == 1
    assert cands[0]["id"] == p_partial_ref["id"]
    assert Decimal(str(cands[0]["available"])) == Decimal("70.00")

    # Apply to the 100.00 invoice → 70.00 net applied, 30.00 due, status partial
    r = await client.post(
        f"/api/v1/billing/invoices/{inv.id}/apply-on-account",
        json={},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    res = r.json()["data"]
    assert res["invoice_status"] == "partial"
    assert Decimal(str(res["total_paid"])) == Decimal("70.00")
    assert Decimal(str(res["balance_due"])) == Decimal("30.00")
    assert Decimal(str(res["applied_amount"])) == Decimal("70.00")
    assert Decimal(str(res["links"][0]["imputed_amount"])) == Decimal("70.00")

    # Nothing left available afterwards
    cands_after = (
        await client.get(
            f"/api/v1/billing/invoices/{inv.id}/on-account-candidates", headers=auth_headers
        )
    ).json()["data"]
    assert cands_after == []


@pytest.mark.asyncio
async def test_mixed_budget_and_on_account_payment_only_offers_on_account_part(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    budget = await _budget(db_session, test_clinic, test_patient, "200.00")
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [
            {"target_type": "budget", "target_id": str(budget.id), "amount": "60.00"},
            {"target_type": "on_account", "amount": "40.00"},
        ],
    )
    inv_manual = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    await _issue(client, auth_headers, inv_manual.id)

    cands = (
        await client.get(
            f"/api/v1/billing/invoices/{inv_manual.id}/on-account-candidates", headers=auth_headers
        )
    ).json()["data"]
    assert [(c["id"], Decimal(str(c["available"]))) for c in cands] == [
        (payment["id"], Decimal("40.00"))
    ]

    r = await client.post(
        f"/api/v1/billing/invoices/{inv_manual.id}/apply-on-account",
        json={},
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text
    res = r.json()["data"]
    assert res["invoice_status"] == "partial"
    assert Decimal(str(res["total_paid"])) == Decimal("40.00")
    assert Decimal(str(res["balance_due"])) == Decimal("60.00")


@pytest.mark.asyncio
async def test_guard_rails_budget_draft_paid_historical_credit_note_409(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    await _pay_on_account(client, auth_headers, test_patient.id, "200.00")

    # 1. Budget invoice → 409 pointing to reassigning payment to the budget
    budget = await _budget(db_session, test_clinic, test_patient, "100.00")
    inv_budget = await _draft_invoice(
        db_session, test_clinic, test_patient, "100.00", budget=budget
    )
    await _issue(client, auth_headers, inv_budget.id)

    cand_budget = await client.get(
        f"/api/v1/billing/invoices/{inv_budget.id}/on-account-candidates", headers=auth_headers
    )
    assert cand_budget.status_code == 200
    assert cand_budget.json()["data"] == []

    r_budget = await client.post(
        f"/api/v1/billing/invoices/{inv_budget.id}/apply-on-account",
        json={},
        headers=auth_headers,
    )
    assert r_budget.status_code == 409
    err_body = r_budget.json()
    err_text = str(err_body.get("message") or err_body.get("detail") or "").lower()
    assert "budget" in err_text

    # 2. Draft invoice → 409
    inv_draft = await _draft_invoice(db_session, test_clinic, test_patient, "80.00", budget=None)
    r_draft = await client.post(
        f"/api/v1/billing/invoices/{inv_draft.id}/apply-on-account",
        json={},
        headers=auth_headers,
    )
    assert r_draft.status_code == 409

    # 3. Paid invoice → 409
    inv_paid = await _draft_invoice(db_session, test_clinic, test_patient, "50.00", budget=None)
    await _issue(client, auth_headers, inv_paid.id)
    await _pay_invoice(client, auth_headers, inv_paid.id, "50.00")
    r_paid = await client.post(
        f"/api/v1/billing/invoices/{inv_paid.id}/apply-on-account",
        json={},
        headers=auth_headers,
    )
    assert r_paid.status_code == 409

    # 4. Historical invoice → 409
    inv_hist = await _draft_invoice(db_session, test_clinic, test_patient, "50.00", budget=None)
    inv_hist.status = "issued"
    inv_hist.is_historical = True
    await db_session.commit()
    r_hist = await client.post(
        f"/api/v1/billing/invoices/{inv_hist.id}/apply-on-account",
        json={},
        headers=auth_headers,
    )
    assert r_hist.status_code == 409

    # 5. Credit note → 409
    inv_cn = await _draft_invoice(db_session, test_clinic, test_patient, "-50.00", budget=None)
    inv_cn.status = "issued"
    inv_cn.credit_note_for_id = inv_paid.id
    await db_session.commit()
    r_cn = await client.post(
        f"/api/v1/billing/invoices/{inv_cn.id}/apply-on-account",
        json={},
        headers=auth_headers,
    )
    assert r_cn.status_code == 409


@pytest.mark.asyncio
async def test_wrong_clinic_404_and_permission_gate(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    inv = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    await _issue(client, auth_headers, inv.id)
    await _pay_on_account(client, auth_headers, test_patient.id, "100.00")

    # Second clinic + admin user
    other_clinic = Clinic(
        id=uuid4(),
        name="Other Clinic",
        tax_id="B99999999",
        currency="EUR",
    )
    other_user = User(
        id=uuid4(),
        email=f"other-{uuid4().hex[:6]}@example.test",
        password_hash=hash_password("TestPass123!"),
        first_name="Other",
        last_name="Admin",
        is_active=True,
    )
    db_session.add_all([other_clinic, other_user])
    await db_session.flush()
    db_session.add(
        ClinicMembership(
            id=uuid4(),
            user_id=other_user.id,
            clinic_id=other_clinic.id,
            role="admin",
        )
    )
    # Hygienist in test_clinic (has billing.read only, NOT billing.write)
    hygienist = User(
        id=uuid4(),
        email=f"hyg-{uuid4().hex[:6]}@example.test",
        password_hash=hash_password("TestPass123!"),
        first_name="Hyg",
        last_name="ReadOnly",
        is_active=True,
    )
    db_session.add(hygienist)
    await db_session.flush()
    db_session.add(
        ClinicMembership(
            id=uuid4(),
            user_id=hygienist.id,
            clinic_id=test_clinic.id,
            role="hygienist",
        )
    )
    await db_session.commit()

    other_headers = {
        "Authorization": f"Bearer {create_access_token(other_user.id, clinic_id=other_clinic.id)}"
    }
    hyg_headers = {
        "Authorization": f"Bearer {create_access_token(hygienist.id, clinic_id=test_clinic.id)}"
    }

    # Wrong clinic → 404 on both endpoints
    r_cand = await client.get(
        f"/api/v1/billing/invoices/{inv.id}/on-account-candidates", headers=other_headers
    )
    assert r_cand.status_code == 404
    r_apply = await client.post(
        f"/api/v1/billing/invoices/{inv.id}/apply-on-account", json={}, headers=other_headers
    )
    assert r_apply.status_code == 404

    # Hygienist can read candidates (billing.read) but cannot apply (403, needs billing.write)
    r_hyg_cand = await client.get(
        f"/api/v1/billing/invoices/{inv.id}/on-account-candidates", headers=hyg_headers
    )
    assert r_hyg_cand.status_code == 200
    assert len(r_hyg_cand.json()["data"]) == 1

    r_hyg_apply = await client.post(
        f"/api/v1/billing/invoices/{inv.id}/apply-on-account", json={}, headers=hyg_headers
    )
    assert r_hyg_apply.status_code == 403


@pytest.mark.asyncio
async def test_concurrent_double_apply_cannot_overlink(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    """Two concurrent transactions applying the same payment cannot over-link."""
    payment = await _pay_on_account(client, auth_headers, test_patient.id, "100.00")
    inv = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    await _issue(client, auth_headers, inv.id)
    actor_id = await _user_id(db_session)

    engine = create_async_engine(settings.DATABASE_URL, echo=False, poolclass=NullPool)
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def _run_apply() -> tuple[str, int]:
        async with session_maker() as s:
            try:
                links, status, _, _, _ = await InvoicePaymentService.apply_on_account(
                    s, test_clinic.id, inv.id, actor_id
                )
                await s.commit()
                return status, len(links)
            except OnAccountApplyConflictError:
                await s.rollback()
                return "conflict", 0

    try:
        results = await asyncio.gather(_run_apply(), _run_apply())
    finally:
        await engine.dispose()

    # Exactly one transaction linked the payment; the second saw paid after lock
    assert sorted(results) == [("conflict", 0), ("paid", 1)]

    links = (
        (
            await db_session.execute(
                select(InvoicePayment).where(
                    InvoicePayment.clinic_id == test_clinic.id,
                    InvoicePayment.payment_id == UUID(payment["id"]),
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(links) == 1
    assert links[0].amount == Decimal("100.00")


@pytest.mark.asyncio
async def test_concurrent_apply_across_two_invoices_cannot_overlink_payment(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    """Two manual invoices racing for the same on-account payment cannot exceed its balance."""
    payment = await _pay_on_account(client, auth_headers, test_patient.id, "100.00")
    inv1 = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    inv2 = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    await _issue(client, auth_headers, inv1.id)
    await _issue(client, auth_headers, inv2.id)
    actor_id = await _user_id(db_session)

    engine = create_async_engine(settings.DATABASE_URL, echo=False, poolclass=NullPool)
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def _run_apply(target_invoice_id: UUID) -> Decimal:
        async with session_maker() as s:
            _, _, _, _, applied = await InvoicePaymentService.apply_on_account(
                s, test_clinic.id, target_invoice_id, actor_id
            )
            await s.commit()
            return applied

    try:
        applied_amounts = await asyncio.gather(_run_apply(inv1.id), _run_apply(inv2.id))
    finally:
        await engine.dispose()

    assert sorted(applied_amounts) == [Decimal("0.00"), Decimal("100.00")]

    links = (
        (
            await db_session.execute(
                select(InvoicePayment).where(
                    InvoicePayment.clinic_id == test_clinic.id,
                    InvoicePayment.payment_id == UUID(payment["id"]),
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(links) == 1
    assert links[0].amount == Decimal("100.00")


@pytest.mark.asyncio
async def test_payment_ids_subset_selection_and_validation(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    p1 = await _pay_on_account(
        client, auth_headers, test_patient.id, "30.00", payment_date=TODAY - timedelta(days=3)
    )
    p2 = await _pay_on_account(
        client, auth_headers, test_patient.id, "40.00", payment_date=TODAY - timedelta(days=2)
    )
    p3 = await _pay_on_account(
        client, auth_headers, test_patient.id, "50.00", payment_date=TODAY - timedelta(days=1)
    )

    inv = await _draft_invoice(db_session, test_clinic, test_patient, "60.00", budget=None)
    await _issue(client, auth_headers, inv.id)

    # Both payment_id and payment_ids → 422
    r_both = await client.post(
        f"/api/v1/billing/invoices/{inv.id}/apply-on-account",
        json={"payment_id": p1["id"], "payment_ids": [p2["id"]]},
        headers=auth_headers,
    )
    assert r_both.status_code == 422

    # Unknown payment_id → 404
    r_unknown = await client.post(
        f"/api/v1/billing/invoices/{inv.id}/apply-on-account",
        json={"payment_id": str(uuid4())},
        headers=auth_headers,
    )
    assert r_unknown.status_code == 404

    # Select only [p2, p3] (skipping p1): links 40 from p2 + 20 from p3
    r_sub = await client.post(
        f"/api/v1/billing/invoices/{inv.id}/apply-on-account",
        json={"payment_ids": [p2["id"], p3["id"]]},
        headers=auth_headers,
    )
    assert r_sub.status_code == 200, r_sub.text
    data = r_sub.json()["data"]
    assert data["invoice_status"] == "paid"
    assert [(link["payment_id"], Decimal(str(link["amount"]))) for link in data["links"]] == [
        (p2["id"], Decimal("40.00")),
        (p3["id"], Decimal("20.00")),
    ]
