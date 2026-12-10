"""The budget ↔ invoice bridge imputes money net of refunds (#1030).

A link keeps the gross part of the payment it carries, and the refunds of
the payment are split over its links (``split_refund``, #1315). The bridge
sizes each new link so that its *net* covers the invoice's balance: 1000
collected on a quote and 500 refunded is 500 still collected, which pays a
500 invoice of that quote in full, whichever came first.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.billing.models import InvoicePayment
from app.modules.patients.models import Patient

from .test_payment_bridge import _budget, _draft_invoice, _issue, _pay


async def _refund(client: AsyncClient, headers: dict, payment_id, amount: str) -> None:
    r = await client.post(
        f"/api/v1/payments/{payment_id}/refunds",
        json={"amount": amount, "method": "cash", "reason_code": "other"},
        headers=headers,
    )
    assert r.status_code == 201, r.text


async def _invoice(client: AsyncClient, headers: dict, invoice_id) -> tuple:
    data = (await client.get(f"/api/v1/billing/invoices/{invoice_id}", headers=headers)).json()[
        "data"
    ]
    return data["status"], Decimal(str(data["total_paid"])), Decimal(str(data["balance_due"]))


async def _collect_on_quote(client, headers, patient, budget, amount: str) -> dict:
    return await _pay(
        client,
        headers,
        patient.id,
        [{"target_type": "budget", "target_id": str(budget.id), "amount": amount}],
    )


@pytest.mark.asyncio
async def test_refund_then_invoice_is_paid_by_the_net(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    """The issue's case: 1000 collected, 500 refunded, a 500 invoice is paid."""
    budget = await _budget(db_session, test_clinic, test_patient, "1000.00")
    payment = await _collect_on_quote(client, auth_headers, test_patient, budget, "1000.00")
    await _refund(client, auth_headers, payment["id"], "500.00")

    inv = await _draft_invoice(db_session, test_clinic, test_patient, "500.00", budget)
    await _issue(client, auth_headers, inv.id)

    assert await _invoice(client, auth_headers, inv.id) == (
        "paid",
        Decimal("500.00"),
        Decimal("0.00"),
    )


@pytest.mark.asyncio
async def test_invoice_then_refund_of_the_unimputed_part_keeps_it_paid(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    """Same money, other order: the refund re-imputes the rest of the payment."""
    budget = await _budget(db_session, test_clinic, test_patient, "1000.00")
    payment = await _collect_on_quote(client, auth_headers, test_patient, budget, "1000.00")
    inv = await _draft_invoice(db_session, test_clinic, test_patient, "500.00", budget)
    await _issue(client, auth_headers, inv.id)
    assert (await _invoice(client, auth_headers, inv.id))[0] == "paid"

    await _refund(client, auth_headers, payment["id"], "500.00")

    assert await _invoice(client, auth_headers, inv.id) == (
        "paid",
        Decimal("500.00"),
        Decimal("0.00"),
    )


@pytest.mark.asyncio
async def test_refund_larger_than_the_rest_leaves_the_invoice_partial(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    """1000 collected, 800 refunded: 200 net pays 200 of a 500 invoice."""
    budget = await _budget(db_session, test_clinic, test_patient, "1000.00")
    payment = await _collect_on_quote(client, auth_headers, test_patient, budget, "1000.00")
    await _refund(client, auth_headers, payment["id"], "800.00")

    inv = await _draft_invoice(db_session, test_clinic, test_patient, "500.00", budget)
    await _issue(client, auth_headers, inv.id)

    assert await _invoice(client, auth_headers, inv.id) == (
        "partial",
        Decimal("200.00"),
        Decimal("300.00"),
    )
    links = (await db_session.execute(select(InvoicePayment.amount))).scalars().all()
    assert links == [Decimal("1000.00")]


@pytest.mark.asyncio
async def test_fully_refunded_payment_is_not_imputed(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    budget = await _budget(db_session, test_clinic, test_patient, "300.00")
    payment = await _collect_on_quote(client, auth_headers, test_patient, budget, "300.00")
    await _refund(client, auth_headers, payment["id"], "300.00")

    inv = await _draft_invoice(db_session, test_clinic, test_patient, "300.00", budget)
    await _issue(client, auth_headers, inv.id)

    assert await _invoice(client, auth_headers, inv.id) == (
        "issued",
        Decimal("0.00"),
        Decimal("300.00"),
    )
    assert (await db_session.execute(select(InvoicePayment.id))).first() is None


@pytest.mark.asyncio
async def test_odd_cents_two_invoices_add_up_to_the_net(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    """100.00 collected, 33.33 refunded: 66.67 net over two invoices, to the cent."""
    budget = await _budget(db_session, test_clinic, test_patient, "100.00")
    payment = await _collect_on_quote(client, auth_headers, test_patient, budget, "100.00")
    await _refund(client, auth_headers, payment["id"], "33.33")

    first = await _draft_invoice(db_session, test_clinic, test_patient, "33.33", budget)
    await _issue(client, auth_headers, first.id)
    second = await _draft_invoice(db_session, test_clinic, test_patient, "50.00", budget)
    await _issue(client, auth_headers, second.id)

    assert await _invoice(client, auth_headers, first.id) == (
        "paid",
        Decimal("33.33"),
        Decimal("0.00"),
    )
    assert await _invoice(client, auth_headers, second.id) == (
        "partial",
        Decimal("33.34"),
        Decimal("16.66"),
    )


@pytest.mark.asyncio
async def test_legacy_gross_link_is_topped_up_on_the_next_reconcile(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    """A link written by the gross rule is left alone until the next reconcile.

    Pre-#1030 state: 1000 collected, 500 refunded, a 500 invoice linked for
    500 gross (paid 250, due 250). Nothing rewrites it on its own; the next
    reconcile of the payment imputes the unlinked rest net and pays it.
    """
    from app.modules.billing.payment_bridge import reconcile_payment

    from .test_payment_bridge import _user_id

    budget = await _budget(db_session, test_clinic, test_patient, "1000.00")
    payment = await _collect_on_quote(client, auth_headers, test_patient, budget, "1000.00")
    await _refund(client, auth_headers, payment["id"], "500.00")
    inv = await _draft_invoice(db_session, test_clinic, test_patient, "500.00", budget)
    inv.status = "partial"
    inv.issue_date = date.today()
    actor = await _user_id(db_session)
    db_session.add(
        InvoicePayment(
            clinic_id=test_clinic.id,
            invoice_id=inv.id,
            payment_id=UUID(payment["id"]),
            amount=Decimal("500.00"),
            created_by=actor,
        )
    )
    await db_session.commit()
    assert (await _invoice(client, auth_headers, inv.id))[1:] == (
        Decimal("250.00"),
        Decimal("250.00"),
    )

    await reconcile_payment(
        db_session, clinic_id=test_clinic.id, payment_id=UUID(payment["id"]), actor_id=actor
    )
    await db_session.commit()

    assert await _invoice(client, auth_headers, inv.id) == (
        "paid",
        Decimal("500.00"),
        Decimal("0.00"),
    )


@pytest.mark.asyncio
async def test_link_readers_count_what_reached_the_invoice(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
) -> None:
    """The issue's case carries a 1000 link on a 500 invoice; nobody shows 1000.

    500 of the link is the share of a refund made before the invoice, so the
    billing report, the export and the invoice's payment rows count 500 and
    no refund for it. A refund made after a link stays gross in the report
    (``test_total_paid_stays_gross_on_purpose``).
    """
    from app.modules.accounting_export.service import AccountingExportService
    from app.modules.reports.services.billing import BillingReportService

    budget = await _budget(db_session, test_clinic, test_patient, "1000.00")
    payment = await _collect_on_quote(client, auth_headers, test_patient, budget, "1000.00")
    await _refund(client, auth_headers, payment["id"], "500.00")
    inv = await _draft_invoice(db_session, test_clinic, test_patient, "500.00", budget)
    await _issue(client, auth_headers, inv.id)
    links = (await db_session.execute(select(InvoicePayment.amount))).scalars().all()
    assert links == [Decimal("1000.00")]

    # The helper dates the payment on the server's day, not the clinic's.
    day = date.fromisoformat(payment["payment_date"])
    # Production reads in a fresh session; this one shares the test's
    # identity map (#188), where the payment's refunds may be stale.
    clinic_id, invoice_id = test_clinic.id, inv.id
    db_session.expire_all()
    summary = await BillingReportService.get_summary(db_session, clinic_id, day, day)
    assert Decimal(str(summary["total_paid"])) == Decimal("500.00")
    methods = await BillingReportService.get_by_payment_method(db_session, clinic_id, day, day)
    assert [
        (row["payment_method"], row["total_amount"], row["payment_count"]) for row in methods
    ] == [("cash", Decimal("500.00"), 1)]

    invoices = await AccountingExportService.fetch(db_session, clinic_id, None, None, None)
    rows = AccountingExportService.payment_rows(
        invoices, await AccountingExportService.refund_shares(db_session, clinic_id, invoices)
    )
    assert [row["importe"] for row in rows] == [Decimal("500.00")]

    detail = (
        await client.get(f"/api/v1/billing/invoices/{invoice_id}", headers=auth_headers)
    ).json()["data"]
    assert [Decimal(str(ip["imputed_amount"])) for ip in detail["invoice_payments"]] == [
        Decimal("500.00")
    ]
    listed = (
        await client.get(f"/api/v1/billing/invoices/{invoice_id}/payments", headers=auth_headers)
    ).json()["data"]
    assert [Decimal(str(ip["imputed_amount"])) for ip in listed] == [Decimal("500.00")]
