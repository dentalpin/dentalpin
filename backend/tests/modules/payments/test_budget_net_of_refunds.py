"""Refunds are netted out of "collected on a budget" and "on account" (#1030).

A refund belongs to the payment; each allocation carries its
proportional share (``net_allocations``, the rule billing uses for
invoice links). Before the fix every budget-side read summed the gross
``PaymentAllocation.amount``.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.modules.payments.test_cross_module_summaries import _create_budget, _setup_clinic


async def _pay(client, headers, clinic_id, patient_id, amount, allocations) -> str:
    resp = await client.post(
        f"/api/v1/payments?clinic_id={clinic_id}",
        headers=headers,
        json={
            "patient_id": patient_id,
            "amount": amount,
            "method": "cash",
            "payment_date": date.today().isoformat(),
            "allocations": allocations,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["data"]["id"]


async def _refund(client, headers, clinic_id, payment_id, amount) -> None:
    resp = await client.post(
        f"/api/v1/payments/{payment_id}/refunds?clinic_id={clinic_id}",
        headers=headers,
        json={"amount": amount, "method": "cash", "reason_code": "other"},
    )
    assert resp.status_code == 201, resp.text


async def _budget_summary(client, headers, clinic_id, budget_ids) -> dict:
    resp = await client.post(
        f"/api/v1/payments/summary/by-budgets?clinic_id={clinic_id}",
        headers=headers,
        json={"budget_ids": [str(b) for b in budget_ids]},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["summaries"]


async def _status_ids(client, headers, clinic_id, status) -> list[str]:
    resp = await client.get(
        f"/api/v1/payments/filters/budgets-by-status?clinic_id={clinic_id}&status={status}",
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["budget_ids"]


@pytest.mark.asyncio
async def test_fully_refunded_budget_payment_is_not_collected(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession
):
    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id, patient_id = setup["clinic_id"], setup["patient_id"]
    budget = await _create_budget(
        db_session, clinic_id, patient_id, Decimal("1000.00"), setup["user_id"]
    )

    payment_id = await _pay(
        client,
        auth_headers,
        clinic_id,
        patient_id,
        "1000.00",
        [{"target_type": "budget", "target_id": str(budget.id), "amount": "1000.00"}],
    )
    await _refund(client, auth_headers, clinic_id, payment_id, "1000.00")

    s = (await _budget_summary(client, auth_headers, clinic_id, [budget.id]))[str(budget.id)]
    assert Decimal(s["collected"]) == Decimal("0")
    assert Decimal(s["pending"]) == Decimal("1000.00")
    assert s["payment_status"] == "unpaid"

    assert str(budget.id) in await _status_ids(client, auth_headers, clinic_id, "unpaid")
    assert str(budget.id) not in await _status_ids(client, auth_headers, clinic_id, "paid")

    # BudgetPaymentsCard sums ``amount - refunded`` of this endpoint.
    resp = await client.get(
        f"/api/v1/payments/budgets/{budget.id}/allocations?clinic_id={clinic_id}",
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    [row] = resp.json()["data"]
    assert Decimal(row["amount"]) == Decimal("1000.00")
    assert Decimal(row["refunded"]) == Decimal("1000.00")


@pytest.mark.asyncio
async def test_fully_refunded_advance_leaves_nothing_on_account(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession
):
    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id, patient_id = setup["clinic_id"], setup["patient_id"]

    payment_id = await _pay(
        client,
        auth_headers,
        clinic_id,
        patient_id,
        "500.00",
        [{"target_type": "on_account", "amount": "500.00"}],
    )
    await _refund(client, auth_headers, clinic_id, payment_id, "500.00")

    resp = await client.get(
        f"/api/v1/payments/patients/{patient_id}/ledger?clinic_id={clinic_id}",
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    ledger = resp.json()["data"]
    assert Decimal(ledger["total_paid"]) == Decimal("0")
    assert Decimal(ledger["on_account_balance"]) == Decimal("0")

    resp = await client.post(
        f"/api/v1/payments/summary/by-patients?clinic_id={clinic_id}",
        headers=auth_headers,
        json={"patient_ids": [patient_id]},
    )
    assert resp.status_code == 200, resp.text
    s = resp.json()["data"]["summaries"][patient_id]
    assert Decimal(s["on_account_balance"]) == Decimal("0")


@pytest.mark.asyncio
async def test_partial_refund_is_shared_proportionally(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession
):
    """150 = 100 budget + 50 on account, 30 refunded: 20 off the budget, 10
    off the account, so the budget is partial at 80."""
    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id, patient_id = setup["clinic_id"], setup["patient_id"]
    budget = await _create_budget(
        db_session, clinic_id, patient_id, Decimal("100.00"), setup["user_id"]
    )

    payment_id = await _pay(
        client,
        auth_headers,
        clinic_id,
        patient_id,
        "150.00",
        [
            {"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"},
            {"target_type": "on_account", "amount": "50.00"},
        ],
    )
    await _refund(client, auth_headers, clinic_id, payment_id, "30.00")

    s = (await _budget_summary(client, auth_headers, clinic_id, [budget.id]))[str(budget.id)]
    assert Decimal(s["collected"]) == Decimal("80.00")
    assert Decimal(s["pending"]) == Decimal("20.00")
    assert s["payment_status"] == "partial"
    assert str(budget.id) in await _status_ids(client, auth_headers, clinic_id, "partial")

    resp = await client.get(
        f"/api/v1/payments/patients/{patient_id}/ledger?clinic_id={clinic_id}",
        headers=auth_headers,
    )
    assert Decimal(resp.json()["data"]["on_account_balance"]) == Decimal("40.00")


@pytest.mark.asyncio
async def test_refund_shares_add_up_in_cents(
    client: AsyncClient, auth_headers: dict, db_session: AsyncSession
):
    """50.00 refunded over three thirds of 100.00: the shares are cent steps
    of the running total (16.67 / 16.66 / 16.67), not 16.67 x 3, so the
    budgets' collected still adds up to the payment's net 50.00."""
    setup = await _setup_clinic(db_session, auth_headers, client)
    clinic_id, patient_id, user_id = setup["clinic_id"], setup["patient_id"], setup["user_id"]
    budgets = [
        await _create_budget(db_session, clinic_id, patient_id, Decimal("100.00"), user_id)
        for _ in range(3)
    ]

    payment_id = await _pay(
        client,
        auth_headers,
        clinic_id,
        patient_id,
        "100.00",
        [
            {"target_type": "budget", "target_id": str(b.id), "amount": amount}
            for b, amount in zip(budgets, ("33.33", "33.33", "33.34"), strict=True)
        ],
    )
    await _refund(client, auth_headers, clinic_id, payment_id, "50.00")

    summaries = await _budget_summary(client, auth_headers, clinic_id, [b.id for b in budgets])
    collected = [Decimal(summaries[str(b.id)]["collected"]) for b in budgets]
    assert sum(collected) == Decimal("50.00")
    assert all(Decimal("16.66") <= c <= Decimal("16.67") for c in collected)
