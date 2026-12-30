"""On-account availability must agree across the invoice dialog and the ledger."""

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.auth.models import Clinic
from app.modules.billing.service import InvoicePaymentService
from app.modules.payments.models import PaymentAllocation
from app.modules.payments.service import LedgerService, PaymentReadService

from .test_payment_bridge import _budget, _draft_invoice, _issue, _pay
from .test_payment_bridge_net_of_refunds import _refund


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("budget_amount", "advance", "refunds", "collected", "available", "first", "second"),
    [
        ("50.00", "50.00", ["30.00"], "35.00", "35.00", "5.00", "10.00"),
        ("50.00", "50.00", ["30.00", "70.00"], "0.00", "0.00", None, None),
        ("0.00", "100.00", ["0.01", "0.02"], "0.00", "99.97", "10.01", "15.02"),
    ],
)
async def test_refunded_advance_readings(
    client,
    auth_headers,
    db_session,
    test_clinic,
    test_patient,
    budget_amount,
    advance,
    refunds,
    collected,
    available,
    first,
    second,
):
    clinic, patient = test_clinic, test_patient
    quote = await _budget(db_session, clinic, patient, "100.00")
    allocations = [{"target_type": "on_account", "amount": advance}]
    if Decimal(budget_amount):
        allocations.insert(
            0, {"target_type": "budget", "target_id": str(quote.id), "amount": budget_amount}
        )
    payment = await _pay(client, auth_headers, patient.id, allocations)
    for refund in refunds:
        await _refund(client, auth_headers, payment["id"], refund)

    invoice = await _draft_invoice(db_session, clinic, patient, "100.00", None)
    await _issue(client, auth_headers, invoice.id)
    other = Clinic(id=uuid4(), name="Other test clinic", tax_id="B87654321")
    db_session.add(other)
    await db_session.commit()
    quote_summary = await PaymentReadService.summaries_by_budgets(db_session, clinic.id, [quote.id])
    assert quote_summary[quote.id].collected == Decimal(collected)
    collected = Decimal(collected)
    remaining = Decimal(available)
    assert collected + remaining == Decimal(payment["amount"]) - sum(map(Decimal, refunds))

    async def check_readings(expected):
        ledger = await LedgerService.get_patient_ledger(db_session, clinic.id, patient.id, "EUR")
        summaries = await PaymentReadService.summaries_by_patients(
            db_session, clinic.id, [patient.id]
        )
        candidates = await InvoicePaymentService.list_on_account_candidates(
            db_session, clinic.id, invoice.id
        )
        assert [c["available"] for c in candidates] == ([expected] if expected else [])
        assert ledger.on_account_balance == summaries[patient.id].on_account_balance == expected
        assert (
            await PaymentReadService.total_collected_for_budget(db_session, clinic.id, quote.id)
            == collected
        )
        assert (
            await PaymentReadService.on_account_balances(db_session, other.id, [patient.id]) == {}
        )
        assert (
            await PaymentReadService.total_collected_for_budget(db_session, other.id, quote.id) == 0
        )

    await check_readings(remaining)
    for amount in (first, second):
        if amount is None:
            continue
        target = await _draft_invoice(db_session, clinic, patient, amount, None)
        await _issue(client, auth_headers, target.id)
        result = await client.post(
            f"/api/v1/billing/invoices/{target.id}/apply-on-account", headers=auth_headers
        )
        assert result.status_code == 200, result.text
        assert Decimal(str(result.json()["data"]["applied_amount"])) == Decimal(amount)
        remaining -= Decimal(amount)
        await check_readings(remaining)

    result = await client.post(
        f"/api/v1/billing/invoices/{invoice.id}/apply-on-account", headers=auth_headers
    )
    assert result.status_code == 200, result.text
    assert Decimal(str(result.json()["data"]["applied_amount"])) == remaining
    await check_readings(Decimal("0"))
    stored = await db_session.scalars(
        select(PaymentAllocation.amount).where(
            PaymentAllocation.clinic_id == clinic.id, PaymentAllocation.payment_id == payment["id"]
        )
    )
    assert sorted(stored) == sorted(Decimal(a["amount"]) for a in allocations)
