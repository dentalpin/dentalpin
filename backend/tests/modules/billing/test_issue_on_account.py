"""Issue manual invoices with previously collected on-account payments (#1779)."""

import asyncio
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import settings
from app.core.auth.models import Clinic
from app.core.events import EventType, event_bus
from app.modules.billing.models import InvoicePayment, InvoiceSeries
from app.modules.billing.service import InvoiceService
from app.modules.billing.workflow import InvoiceWorkflowService
from app.modules.patient_timeline.models import PatientTimeline
from app.modules.payments.models import Payment, PaymentAllocation

from .test_apply_on_account import TODAY, _get_invoice, _get_ledger, _pay_on_account, _refund
from .test_payment_bridge import _budget, _draft_invoice, _issue, _pay, _pay_invoice, _user_id

pytestmark = pytest.mark.asyncio


async def _issue_with_account(client, headers, invoice_id, **options):
    response = await client.post(
        f"/api/v1/billing/invoices/{invoice_id}/issue",
        json={"apply_on_account": True, **options},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _assert_no_application(client, headers, db, invoice_id):
    history = await client.get(f"/api/v1/billing/invoices/{invoice_id}/history", headers=headers)
    assert history.status_code == 200, history.text
    [issued] = [row for row in history.json()["data"] if row["action"] == "issued"]
    assert "on_account_application" not in issued["new_state"]
    timeline = await db.scalar(
        select(PatientTimeline).where(
            PatientTimeline.source_id == invoice_id,
            PatientTimeline.event_type == EventType.INVOICE_ISSUED,
        )
    )
    assert timeline is not None
    assert "on_account_application" not in timeline.event_data


@pytest.mark.parametrize("choice", [{}, {"apply_on_account": False}])
async def test_issue_requires_explicit_opt_in(
    client, auth_headers, test_clinic, test_patient, db_session, choice
):
    payment = await _pay_on_account(client, auth_headers, test_patient.id, "100.00")
    invoice = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    response = await client.post(
        f"/api/v1/billing/invoices/{invoice.id}/issue", json=choice, headers=auth_headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"] == "issued"
    assert await db_session.scalar(select(InvoicePayment.id)) is None
    await _assert_no_application(client, auth_headers, db_session, invoice.id)

    candidates = await client.get(
        f"/api/v1/billing/invoices/{invoice.id}/on-account-candidates", headers=auth_headers
    )
    assert candidates.status_code == 200, candidates.text
    [candidate] = candidates.json()["data"]
    assert candidate["id"] == payment["id"]
    assert Decimal(str(candidate["available"])) == Decimal("100.00")


@pytest.mark.parametrize(
    ("refund", "new_payment", "expected"),
    [("30.00", None, "30.00"), ("60.00", None, "0.00"), (None, "40.00", "60.00")],
)
async def test_issue_recalculates_changed_balance_within_confirmed_amount(
    client, auth_headers, test_clinic, test_patient, db_session, refund, new_payment, expected
):
    payment = await _pay_on_account(client, auth_headers, test_patient.id, "60.00")
    invoice = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    preview = await client.get(
        f"/api/v1/billing/invoices/{invoice.id}/on-account-candidates", headers=auth_headers
    )
    assert preview.status_code == 200, preview.text
    [candidate] = preview.json()["data"]
    assert Decimal(str(candidate["available"])) == Decimal("60.00")

    if refund:
        await _refund(client, auth_headers, payment["id"], refund)
    if new_payment:
        await _pay_on_account(client, auth_headers, test_patient.id, new_payment)
    await _issue_with_account(client, auth_headers, invoice.id, on_account_amount="60.00")
    data = await _get_invoice(client, auth_headers, invoice.id)
    assert Decimal(str(data["total_paid"])) == Decimal(expected)
    assert data["status"] == ("issued" if Decimal(expected) == 0 else "partial")
    if Decimal(expected) == 0:
        await _assert_no_application(client, auth_headers, db_session, invoice.id)


async def test_issue_caps_application_and_uses_remainder_once(
    client, auth_headers, test_clinic, test_patient, db_session
):
    payment = await _pay_on_account(client, auth_headers, test_patient.id, "120.00")
    first = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    second = await _draft_invoice(db_session, test_clinic, test_patient, "50.00", budget=None)
    ledger_before = await _get_ledger(client, auth_headers, test_patient.id)

    result = await _issue_with_account(client, auth_headers, first.id)
    assert result["status"] == "paid"
    first_data = await _get_invoice(client, auth_headers, first.id)
    assert Decimal(str(first_data["total_paid"])) == Decimal("100.00")
    assert Decimal(str(first_data["balance_due"])) == 0

    candidates = await client.get(
        f"/api/v1/billing/invoices/{second.id}/on-account-candidates", headers=auth_headers
    )
    [candidate] = candidates.json()["data"]
    assert Decimal(str(candidate["available"])) == Decimal("20.00")
    await _issue_with_account(client, auth_headers, second.id)
    second_data = await _get_invoice(client, auth_headers, second.id)
    assert second_data["status"] == "partial"
    assert Decimal(str(second_data["total_paid"])) == Decimal("20.00")
    assert Decimal(str(second_data["balance_due"])) == Decimal("30.00")

    retry = await client.post(
        f"/api/v1/billing/invoices/{first.id}/issue",
        json={"apply_on_account": True},
        headers=auth_headers,
    )
    assert retry.status_code == 400
    links = (
        await db_session.scalars(
            select(InvoicePayment).where(InvoicePayment.payment_id == UUID(payment["id"]))
        )
    ).all()
    assert {link.invoice_id: link.amount for link in links} == {
        first.id: Decimal("100.00"),
        second.id: Decimal("20.00"),
    }
    assert len(links) == 2

    ledger_after = await _get_ledger(client, auth_headers, test_patient.id)
    assert ledger_after["total_paid"] == ledger_before["total_paid"]
    assert ledger_after["on_account_balance"] == ledger_before["on_account_balance"]


async def test_issue_applies_fifo_net_of_refunds_and_records_both_histories(
    client, auth_headers, test_clinic, test_patient, db_session
):
    newer = await _pay_on_account(client, auth_headers, test_patient.id, "30.00")
    older = await _pay_on_account(
        client, auth_headers, test_patient.id, "50.00", payment_date=TODAY - timedelta(days=1)
    )
    await _refund(client, auth_headers, older["id"], "10.00")
    draft = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    preview = await client.get(
        f"/api/v1/billing/invoices/{draft.id}/on-account-candidates", headers=auth_headers
    )
    assert [
        (candidate["id"], Decimal(str(candidate["available"])))
        for candidate in preview.json()["data"]
    ] == [(older["id"], Decimal("40.00")), (newer["id"], Decimal("30.00"))]
    await _issue_with_account(client, auth_headers, draft.id)
    data = await _get_invoice(client, auth_headers, draft.id)
    assert data["status"] == "partial"
    assert Decimal(str(data["total_paid"])) == Decimal("70.00")
    assert Decimal(str(data["balance_due"])) == Decimal("30.00")

    expected = {
        "applied_amount": "70.00",
        "links": [
            {"payment_id": older["id"], "gross_amount": "50.00"},
            {"payment_id": newer["id"], "gross_amount": "30.00"},
        ],
    }
    history = await client.get(f"/api/v1/billing/invoices/{draft.id}/history", headers=auth_headers)
    assert history.status_code == 200, history.text
    [issued] = [row for row in history.json()["data"] if row["action"] == "issued"]
    assert issued["new_state"]["on_account_application"] == expected
    timeline = await db_session.scalar(
        select(PatientTimeline).where(
            PatientTimeline.clinic_id == test_clinic.id,
            PatientTimeline.patient_id == test_patient.id,
            PatientTimeline.source_id == draft.id,
            PatientTimeline.event_type == EventType.INVOICE_ISSUED,
        )
    )
    assert timeline is not None
    assert timeline.event_data["on_account_application"] == expected


async def test_issue_skips_unavailable_payments_and_credit_notes(
    client, auth_headers, test_clinic, test_patient, db_session
):
    original = await _draft_invoice(db_session, test_clinic, test_patient, "60.00", budget=None)
    await _issue(client, auth_headers, original.id)
    assert (await _get_invoice(client, auth_headers, original.id))["status"] == "issued"
    linked = await _pay_invoice(client, auth_headers, original.id, "60.00")
    budget = await _budget(db_session, test_clinic, test_patient, "80.00")
    allocated = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [{"target_type": "budget", "target_id": str(budget.id), "amount": "80.00"}],
    )
    draft = await _draft_invoice(db_session, test_clinic, test_patient, "60.00", budget=None)
    await _issue_with_account(client, auth_headers, draft.id)
    assert (await _get_invoice(client, auth_headers, draft.id))["status"] == "issued"

    on_account = await _pay_on_account(client, auth_headers, test_patient.id, "50.00")
    quote_invoice = await _draft_invoice(
        db_session, test_clinic, test_patient, "100.00", budget=budget
    )
    await _issue_with_account(client, auth_headers, quote_invoice.id)
    assert (await _get_invoice(client, auth_headers, quote_invoice.id))["status"] == "partial"

    db_session.add(
        InvoiceSeries(
            clinic_id=test_clinic.id, prefix="RECT", series_type="credit_note", is_default=True
        )
    )
    credit_note = await _draft_invoice(db_session, test_clinic, test_patient, "-60.00", budget=None)
    credit_note.credit_note_for_id = original.id
    await db_session.commit()
    await _issue_with_account(client, auth_headers, credit_note.id)
    credit_data = await _get_invoice(client, auth_headers, credit_note.id)
    assert credit_data["status"] == "issued"
    assert Decimal(str(credit_data["balance_due"])) == Decimal("-60.00")

    historical = await _draft_invoice(db_session, test_clinic, test_patient, "50.00", budget=None)
    historical.is_historical = True
    await db_session.commit()
    response = await client.post(
        f"/api/v1/billing/invoices/{historical.id}/issue",
        json={"apply_on_account": True},
        headers=auth_headers,
    )
    assert response.status_code == 400
    for excluded in (quote_invoice, credit_note, historical):
        candidates = await client.get(
            f"/api/v1/billing/invoices/{excluded.id}/on-account-candidates", headers=auth_headers
        )
        assert candidates.json()["data"] == []

    links = (await db_session.scalars(select(InvoicePayment))).all()
    assert {(str(link.payment_id), link.invoice_id, link.amount) for link in links} == {
        (linked["payment_id"], original.id, Decimal("60.00")),
        (allocated["id"], quote_invoice.id, Decimal("80.00")),
    }
    manual = await _draft_invoice(db_session, test_clinic, test_patient, "50.00", budget=None)
    await _issue_with_account(client, auth_headers, manual.id)
    link = await db_session.scalar(
        select(InvoicePayment).where(InvoicePayment.invoice_id == manual.id)
    )
    assert str(link.payment_id) == on_account["id"]


async def test_issue_cannot_use_on_account_payment_from_another_clinic(
    client, auth_headers, test_clinic, test_patient, db_session
):
    # Separate clinic with a deliberately shared patient ID in the payment
    # row: the invoice must still scope the join to its own clinic.
    other_clinic = Clinic(name="Other Demo", tax_id="DEMO-OTHER")
    db_session.add(other_clinic)
    await db_session.flush()
    payment = Payment(
        clinic_id=other_clinic.id,
        patient_id=test_patient.id,
        amount=Decimal("100.00"),
        currency="EUR",
        method="card",
        payment_date=TODAY,
        recorded_by=await _user_id(db_session),
    )
    db_session.add(payment)
    await db_session.flush()
    db_session.add(
        PaymentAllocation(
            clinic_id=other_clinic.id,
            payment_id=payment.id,
            target_type="on_account",
            amount=payment.amount,
            created_by=payment.recorded_by,
        )
    )
    await db_session.commit()

    draft = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    await _issue_with_account(client, auth_headers, draft.id)
    assert (await _get_invoice(client, auth_headers, draft.id))["status"] == "issued"
    assert await db_session.scalar(select(InvoicePayment.id)) is None


async def test_concurrent_issue_in_different_series_cannot_spend_payment_twice(
    client, auth_headers, test_clinic, test_patient, db_session
):
    payment = await _pay_on_account(client, auth_headers, test_patient.id, "100.00")
    first = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    second = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    alternate = InvoiceSeries(clinic_id=test_clinic.id, prefix="ALT", series_type="invoice")
    db_session.add(alternate)
    await db_session.flush()
    second.series_id = alternate.id
    await db_session.commit()
    actor_id = await _user_id(db_session)
    clinic_id = test_clinic.id

    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    barrier = asyncio.Barrier(2)

    async def issue(invoice_id):
        async with session_maker.begin() as db:
            draft = await InvoiceService.get_invoice(
                db, clinic_id, invoice_id, include_items=True, include_payments=False
            )
            await barrier.wait()
            await InvoiceWorkflowService.issue_invoice(db, draft, actor_id, apply_on_account=True)
            return draft.status

    try:
        statuses = await asyncio.wait_for(asyncio.gather(issue(first.id), issue(second.id)), 15)
    finally:
        await engine.dispose()
    assert sorted(statuses) == ["issued", "paid"]
    links = (
        await db_session.scalars(
            select(InvoicePayment).where(InvoicePayment.payment_id == UUID(payment["id"]))
        )
    ).all()
    assert [link.amount for link in links] == [Decimal("100.00")]


async def test_issue_rolls_back_links_and_timeline_before_retry(
    client, auth_headers, test_clinic, test_patient, db_session
):
    await _pay_on_account(client, auth_headers, test_patient.id, "100.00")
    draft = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget=None)
    invoice_id = draft.id
    clinic_id = test_clinic.id
    actor_id = await _user_id(db_session)

    async def fail_issue(data, *, db):
        assert data["on_account_application"]["applied_amount"] == "100.00"
        raise RuntimeError("synthetic transaction failure")

    event_bus.subscribe(EventType.INVOICE_ISSUED, fail_issue)
    try:
        loaded = await InvoiceService.get_invoice(
            db_session, clinic_id, invoice_id, include_items=True, include_payments=False
        )
        with pytest.raises(RuntimeError, match="synthetic transaction failure"):
            await InvoiceWorkflowService.issue_invoice(
                db_session, loaded, actor_id, apply_on_account=True
            )
        await db_session.rollback()
    finally:
        event_bus.unsubscribe(EventType.INVOICE_ISSUED, fail_issue)

    assert await db_session.scalar(select(InvoicePayment.id)) is None
    assert (
        await db_session.scalar(
            select(PatientTimeline.id).where(PatientTimeline.source_id == invoice_id)
        )
        is None
    )
    assert (await _get_invoice(client, auth_headers, invoice_id))["status"] == "draft"
    await _issue_with_account(client, auth_headers, invoice_id)
    assert (await _get_invoice(client, auth_headers, invoice_id))["status"] == "paid"
