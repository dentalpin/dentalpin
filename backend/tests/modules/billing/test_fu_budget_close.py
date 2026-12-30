from decimal import Decimal

import pytest

from tests.modules.billing.test_payment_bridge import _budget, _draft_invoice, _pay


@pytest.mark.asyncio
async def test_cancel_budget_moves_uninvoiced_payment_on_account(
    client, auth_headers, test_clinic, test_patient, db_session
):
    budget = await _budget(db_session, test_clinic, test_patient, "100.00")
    invoice = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", None)
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [
            {"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"},
        ],
    )
    closed = await client.post(
        f"/api/v1/budget/budgets/{budget.id}/cancel", json={}, headers=auth_headers
    )
    assert closed.status_code == 200, closed.text
    result = await client.get(f"/api/v1/payments/{payment['id']}", headers=auth_headers)
    allocations = result.json()["data"]["allocations"]
    assert [(a["target_type"], Decimal(str(a["amount"]))) for a in allocations] == [
        ("on_account", Decimal("100"))
    ]
    candidates = await client.get(
        f"/api/v1/billing/invoices/{invoice.id}/on-account-candidates", headers=auth_headers
    )
    assert Decimal(str(candidates.json()["data"][0]["available"])) == Decimal("100")
    from sqlalchemy import func, select

    from app.modules.billing.events import on_budget_closed
    from app.modules.payments.models import PaymentHistory

    history = await db_session.scalar(
        select(PaymentHistory).where(
            PaymentHistory.payment_id == payment["id"], PaymentHistory.action == "reallocated"
        )
    )
    assert history.notes == "budget closed"
    await on_budget_closed(
        {"clinic_id": str(test_clinic.id), "budget_id": str(budget.id)}, db=db_session
    )
    count = await db_session.scalar(
        select(func.count(PaymentHistory.id)).where(
            PaymentHistory.payment_id == payment["id"], PaymentHistory.action == "reallocated"
        )
    )
    assert count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("invoiced", ["60.00", "100.00"])
async def test_cancel_keeps_invoiced_part_and_releases_only_remainder(
    invoiced, client, auth_headers, test_clinic, test_patient, db_session
):
    from tests.modules.billing.test_payment_bridge import _issue

    budget = await _budget(db_session, test_clinic, test_patient, "100.00")
    invoice = await _draft_invoice(db_session, test_clinic, test_patient, invoiced, budget)
    await _issue(client, auth_headers, invoice.id)
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [
            {"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"},
        ],
    )
    closed = await client.post(
        f"/api/v1/budget/budgets/{budget.id}/cancel", json={}, headers=auth_headers
    )
    assert closed.status_code == 200, closed.text
    result = await client.get(f"/api/v1/payments/{payment['id']}", headers=auth_headers)
    allocations = result.json()["data"]["allocations"]
    assert sum(
        Decimal(str(a["amount"])) for a in allocations if a["target_type"] == "budget"
    ) == Decimal(invoiced)
    assert sum(
        Decimal(str(a["amount"])) for a in allocations if a["target_type"] == "on_account"
    ) == Decimal("100") - Decimal(invoiced)
    invoice_data = await client.get(f"/api/v1/billing/invoices/{invoice.id}", headers=auth_headers)
    assert Decimal(str(invoice_data.json()["data"]["total_paid"])) == Decimal(invoiced)


@pytest.mark.asyncio
async def test_cancel_leaves_refunded_payment_unchanged(
    client, auth_headers, test_clinic, test_patient, db_session, caplog
):
    budget = await _budget(db_session, test_clinic, test_patient, "100.00")
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [
            {"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"},
        ],
    )
    refund = await client.post(
        f"/api/v1/payments/{payment['id']}/refunds",
        json={"amount": "30.00", "method": "cash", "reason_code": "other"},
        headers=auth_headers,
    )
    assert refund.status_code == 201
    closed = await client.post(
        f"/api/v1/budget/budgets/{budget.id}/cancel", json={}, headers=auth_headers
    )
    assert closed.status_code == 200, closed.text
    result = await client.get(f"/api/v1/payments/{payment['id']}", headers=auth_headers)
    allocations = result.json()["data"]["allocations"]
    assert [(a["target_type"], Decimal(str(a["amount"]))) for a in allocations] == [
        ("budget", Decimal("100"))
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("transition", ["reject", "expire"])
async def test_reject_and_expire_release_payment(
    transition, client, auth_headers, test_clinic, test_patient, db_session
):
    from datetime import date, timedelta

    from app.modules.budget.workflow import BudgetWorkflowService

    budget = await _budget(db_session, test_clinic, test_patient, "100.00")
    budget.status = "sent"
    budget.valid_until = date.today() - timedelta(days=3)
    await db_session.commit()
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [
            {"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"},
        ],
    )
    if transition == "reject":
        result = await client.post(
            f"/api/v1/budget/budgets/{budget.id}/reject", json={}, headers=auth_headers
        )
        assert result.status_code == 200, result.text
    else:
        await BudgetWorkflowService.check_expired_budgets(db_session, test_clinic.id)
        await db_session.commit()
    result = await client.get(f"/api/v1/payments/{payment['id']}", headers=auth_headers)
    assert result.status_code == 200
    assert result.json()["data"]["allocations"][0]["target_type"] == "on_account"


@pytest.mark.asyncio
async def test_cancel_keeps_link_on_previously_issued_voided_invoice(
    client, auth_headers, test_clinic, test_patient, db_session
):
    from sqlalchemy import select

    from app.modules.billing.models import Invoice
    from tests.modules.billing.test_payment_bridge import _issue

    budget = await _budget(db_session, test_clinic, test_patient, "100.00")
    invoice = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget)
    await _issue(client, auth_headers, invoice.id)
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [
            {"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"},
        ],
    )
    stored = await db_session.scalar(select(Invoice).where(Invoice.id == invoice.id))
    stored.status = "voided"
    await db_session.commit()
    closed = await client.post(
        f"/api/v1/budget/budgets/{budget.id}/cancel", json={}, headers=auth_headers
    )
    assert closed.status_code == 200, closed.text
    result = await client.get(f"/api/v1/payments/{payment['id']}", headers=auth_headers)
    assert result.json()["data"]["allocations"][0]["target_type"] == "budget"
    links = await client.get(
        f"/api/v1/billing/invoices/{invoice.id}/payments", headers=auth_headers
    )
    assert len(links.json()["data"]) == 1
