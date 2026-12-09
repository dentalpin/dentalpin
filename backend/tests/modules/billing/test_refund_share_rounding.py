"""A refund of one payment spread over several invoices is split in cents
that add up to the refund (#1315).

Each invoice's share used to be rounded on its own: a 50.00 refund over
three thirds netted 16.67 paid on each invoice, 50.01 in all, for a
payment whose net is 50.00.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.billing.models import InvoicePayment
from app.modules.billing.service import allocate_refunds, split_refund
from app.modules.patients.models import Patient

from .helpers import one_payment_over_invoices
from .test_payment_bridge import _budget, _draft_invoice, _issue, _pay

PRICES = ["33.33", "33.33", "33.34"]


async def _refund(client: AsyncClient, auth_headers: dict, payment_id: str, amount: str) -> None:
    r = await client.post(
        f"/api/v1/payments/{payment_id}/refunds",
        json={"amount": amount, "method": "card", "reason_code": "overpaid"},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text


async def _invoices(client: AsyncClient, auth_headers: dict, ids: list[str]) -> list[dict]:
    out = []
    for invoice_id in ids:
        r = await client.get(f"/api/v1/billing/invoices/{invoice_id}", headers=auth_headers)
        assert r.status_code == 200, r.text
        out.append(r.json()["data"])
    return out


def test_split_refund_adds_up_and_keeps_earlier_cents():
    a, b, c = uuid4(), uuid4(), uuid4()
    links = [(a, Decimal("33.33")), (b, Decimal("33.33")), (c, Decimal("33.34"))]
    shares = split_refund(Decimal("50.00"), Decimal("100.00"), links)
    assert sum(shares.values()) == Decimal("50.00")
    assert sorted(shares.values()) == [Decimal("16.66"), Decimal("16.67"), Decimal("16.67")]

    # Links covering part of the payment get their rounded share; the rest
    # stays with the unimputed part. A link added later (newest last) never
    # moves the cents of the earlier ones.
    first_two = split_refund(Decimal("50.00"), Decimal("100.00"), links[:2])
    assert sum(first_two.values()) == Decimal("33.33")  # 50 × 66.66 / 100 = 33.33
    assert first_two == {k: shares[k] for k in (a, b)}

    # Single link, ROUND_HALF_UP on the exact half cent.
    assert split_refund(Decimal("0.01"), Decimal("2.00"), [(a, Decimal("1.00"))]) == {
        a: Decimal("0.01")
    }
    assert split_refund(Decimal("5.00"), Decimal("0"), [(a, Decimal("1.00"))]) == {
        a: Decimal("0.00")
    }


def _allocate(payment: str, links: list[str], refunds: list[str]):
    link_ids = [uuid4() for _ in links]
    refund_ids = [uuid4() for _ in refunds]
    shares = allocate_refunds(
        list(zip(refund_ids, map(Decimal, refunds), strict=True)),
        Decimal(payment),
        list(zip(link_ids, map(Decimal, links), strict=True)),
    )
    per_refund = [sum(shares[link][r] for link in link_ids) for r in refund_ids]
    per_link = [sum(shares[link].values()) for link in link_ids]
    cells = [v for link in link_ids for v in shares[link].values()]
    return per_refund, per_link, cells


def test_refunds_in_parts_split_their_running_total():
    """Splitting each refund on its own put the half-up cent on the same
    link every time: a payment refunded in full in two parts left -0.01 and
    +0.01 on its invoices."""
    per_refund, per_link, cells = _allocate("100.00", ["50.00", "50.00"], ["33.33", "66.67"])
    assert per_refund == [Decimal("33.33"), Decimal("66.67")]
    assert per_link == [Decimal("50.00"), Decimal("50.00")]

    per_refund, per_link, cells = _allocate("1.00", ["0.50", "0.50"], ["0.01"] * 100)
    assert per_refund == [Decimal("0.01")] * 100
    assert per_link == [Decimal("0.50"), Decimal("0.50")]
    assert min(cells) >= 0


def test_a_refund_share_is_never_negative():
    """Stepping the running total alone gives the middle link -0.01 on the
    second refund here (its rounded running share drops from 0.03 to 0.02)."""
    per_refund, per_link, cells = _allocate(
        "39.00", ["21.76", "0.03", "17.21"], ["33.95", "1.21", "3.84"]
    )
    assert min(cells) >= 0
    assert per_refund == [Decimal("33.95"), Decimal("1.21"), Decimal("3.84")]
    assert per_link == [Decimal("21.76"), Decimal("0.03"), Decimal("17.21")]


@pytest.mark.parametrize(
    ("prices", "payment", "refunds"),
    [
        (["50.00", "50.00"], "100.00", ["33.33", "66.67"]),
        (["0.50", "0.50"], "1.00", ["0.01"] * 100),
    ],
    ids=["two-odd-cent-parts", "hundred-cents"],
)
@pytest.mark.asyncio
async def test_a_payment_refunded_in_full_in_parts_reopens_every_invoice(
    client: AsyncClient,
    auth_headers: dict,
    budget_clinic_setup: dict,
    prices: list[str],
    payment: str,
    refunds: list[str],
):
    ids, payment_id = await one_payment_over_invoices(
        client, auth_headers, budget_clinic_setup, prices, payment
    )
    for amount in refunds:
        await _refund(client, auth_headers, payment_id, amount)

    for inv in await _invoices(client, auth_headers, ids):
        assert (inv["status"], Decimal(str(inv["total_paid"]))) == ("issued", Decimal("0.00"))
        assert Decimal(str(inv["balance_due"])) == Decimal(str(inv["total"]))


@pytest.mark.asyncio
async def test_paid_figures_add_up_to_the_net_payment(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    ids, payment_id = await one_payment_over_invoices(
        client, auth_headers, budget_clinic_setup, PRICES, "100.00"
    )
    await _refund(client, auth_headers, payment_id, "50.00")

    invoices = await _invoices(client, auth_headers, ids)
    paid = [Decimal(str(i["total_paid"])) for i in invoices]
    assert sum(paid) == Decimal("50.00"), paid
    for inv in invoices:
        assert Decimal(str(inv["total_paid"])) + Decimal(str(inv["balance_due"])) == Decimal(
            str(inv["total"])
        )
        assert inv["status"] == "partial"


@pytest.mark.asyncio
async def test_a_one_cent_refund_reopens_exactly_one_invoice(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
):
    """The cent that moves is a real cent: it reopens the invoice that
    carries it and leaves the others paid. Before, each third rounded back
    to fully paid, every invoice stayed ``paid`` and the refund vanished."""
    ids, payment_id = await one_payment_over_invoices(
        client, auth_headers, budget_clinic_setup, PRICES, "100.00"
    )
    assert [i["status"] for i in await _invoices(client, auth_headers, ids)] == ["paid"] * 3

    await _refund(client, auth_headers, payment_id, "0.01")

    invoices = await _invoices(client, auth_headers, ids)
    assert sum(Decimal(str(i["total_paid"])) for i in invoices) == Decimal("99.99")
    assert sorted(i["status"] for i in invoices) == ["paid", "paid", "partial"]
    reopened = next(i for i in invoices if i["status"] == "partial")
    assert Decimal(str(reopened["balance_due"])) == Decimal("0.01")


@pytest.mark.asyncio
async def test_a_changed_link_recomputes_the_other_invoices_of_the_payment(
    client: AsyncClient,
    auth_headers: dict,
    test_clinic: Clinic,
    test_patient: Patient,
    db_session: AsyncSession,
):
    """The cents of a refund follow link order, so shrinking an earlier
    link can move the cent onto an invoice the reconcile did not touch.
    Its stored status must follow, not only its computed balance."""
    budgets, invoices = [], []
    for _ in range(2):
        budget = await _budget(db_session, test_clinic, test_patient, "50.00")
        inv = await _draft_invoice(db_session, test_clinic, test_patient, "50.00", budget)
        await _issue(client, auth_headers, inv.id)
        budgets.append(budget.id)
        invoices.append(inv.id)
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [{"target_type": "budget", "target_id": str(b), "amount": "50.00"} for b in budgets],
    )
    await _refund(client, auth_headers, payment["id"], "0.01")

    # The oldest link carries the cent (0.01 × 50 / 100 = 0.005 → 0.01).
    first_invoice_id = (
        (
            await db_session.execute(
                select(InvoicePayment.invoice_id)
                .where(InvoicePayment.payment_id == payment["id"])
                .order_by(InvoicePayment.created_at, InvoicePayment.id)
            )
        )
        .scalars()
        .first()
    )
    first = 0 if invoices[0] == first_invoice_id else 1
    second = 1 - first
    statuses = [i["status"] for i in await _invoices(client, auth_headers, invoices)]
    assert (statuses[first], statuses[second]) == ("partial", "paid")

    # Shrink the first budget's allocation: its link drops to 40.00, and the
    # cent moves to the second invoice (0.01 × 90 / 100 = 0.009 → 0.01).
    r = await client.post(
        f"/api/v1/payments/{payment['id']}/reallocate",
        json={
            "allocations": [
                {"target_type": "budget", "target_id": str(budgets[first]), "amount": "40.00"},
                {"target_type": "budget", "target_id": str(budgets[second]), "amount": "50.00"},
                {"target_type": "on_account", "amount": "10.00"},
            ]
        },
        headers=auth_headers,
    )
    assert r.status_code == 200, r.text

    db_session.expire_all()
    data = (await _invoices(client, auth_headers, [invoices[second]]))[0]
    assert Decimal(str(data["balance_due"])) == Decimal("0.01")
    assert data["status"] == "partial"
