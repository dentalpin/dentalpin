"""Part C tests: refunded_amount and net_amount on invoice payment links."""

from __future__ import annotations

from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.modules.billing.test_payment_bridge import (
    _budget,
    _draft_invoice,
    _issue,
    _pay,
    _pay_invoice,
)

V = "/api/v1"


@pytest.mark.asyncio
async def test_refunded_lines_full_partial_none_and_split_across_two_invoices(
    client: AsyncClient, auth_headers, test_clinic, test_patient, db_session: AsyncSession
):
    # 1. Invoice with full refund + fresh payment (real case: 30 EUR card x2, one refunded)
    inv = await _draft_invoice(db_session, test_clinic, test_patient, "30.00", None)
    inv_id = inv.id
    await _issue(client, auth_headers, inv_id)
    link1 = await _pay_invoice(client, auth_headers, inv_id, "30.00")
    r_ref = await client.post(
        f"{V}/payments/{link1['payment_id']}/refunds",
        json={"amount": "30.00", "method": "card", "reason_code": "duplicate"},
        headers=auth_headers,
    )
    assert r_ref.status_code == 201
    link2 = await _pay_invoice(client, auth_headers, inv_id, "30.00")

    db_session.expire_all()
    detail = (await client.get(f"{V}/billing/invoices/{inv_id}", headers=auth_headers)).json()[
        "data"
    ]
    assert detail["status"] == "paid"
    by_id = {p["id"]: p for p in detail["invoice_payments"]}
    assert Decimal(str(by_id[link1["id"]]["refunded_amount"])) == Decimal("30.00")
    assert Decimal(str(by_id[link1["id"]]["net_amount"])) == Decimal("0.00")
    assert Decimal(str(by_id[link2["id"]]["refunded_amount"])) == Decimal("0.00")
    assert Decimal(str(by_id[link2["id"]]["net_amount"])) == Decimal("30.00")

    # GET /invoices/{id}/payments matches exact same values
    pay_list = (
        await client.get(f"{V}/billing/invoices/{inv_id}/payments", headers=auth_headers)
    ).json()["data"]
    pay_by_id = {p["id"]: p for p in pay_list}
    assert Decimal(str(pay_by_id[link1["id"]]["refunded_amount"])) == Decimal("30.00")
    assert Decimal(str(pay_by_id[link1["id"]]["net_amount"])) == Decimal("0.00")
    assert Decimal(str(pay_by_id[link2["id"]]["refunded_amount"])) == Decimal("0.00")
    assert Decimal(str(pay_by_id[link2["id"]]["net_amount"])) == Decimal("30.00")

    # 2. Partial refund on a single invoice
    inv_p = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", None)
    inv_p_id = inv_p.id
    await _issue(client, auth_headers, inv_p_id)
    link_p = await _pay_invoice(client, auth_headers, inv_p_id, "100.00")
    r_pref = await client.post(
        f"{V}/payments/{link_p['payment_id']}/refunds",
        json={"amount": "40.00", "method": "card", "reason_code": "other"},
        headers=auth_headers,
    )
    assert r_pref.status_code == 201
    db_session.expire_all()
    detail_p = (await client.get(f"{V}/billing/invoices/{inv_p_id}", headers=auth_headers)).json()[
        "data"
    ]
    lp = detail_p["invoice_payments"][0]
    assert Decimal(str(lp["refunded_amount"])) == Decimal("40.00")
    assert Decimal(str(lp["net_amount"])) == Decimal("60.00")

    # 3. Payment split across two invoices of a budget + partial refund -> proportional split
    budget = await _budget(db_session, test_clinic, test_patient, "200.00")
    i_a = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget)
    i_b = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget)
    i_a_id, i_b_id = i_a.id, i_b.id
    await _issue(client, auth_headers, i_a_id)
    await _issue(client, auth_headers, i_b_id)
    p_split = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [{"target_type": "budget", "target_id": str(budget.id), "amount": "200.00"}],
    )
    r_sref = await client.post(
        f"{V}/payments/{p_split['id']}/refunds",
        json={"amount": "50.00", "method": "cash", "reason_code": "other"},
        headers=auth_headers,
    )
    assert r_sref.status_code == 201
    db_session.expire_all()
    da = (await client.get(f"{V}/billing/invoices/{i_a_id}", headers=auth_headers)).json()["data"]
    db_inv = (await client.get(f"{V}/billing/invoices/{i_b_id}", headers=auth_headers)).json()[
        "data"
    ]
    assert Decimal(str(da["invoice_payments"][0]["refunded_amount"])) == Decimal("25.00")
    assert Decimal(str(da["invoice_payments"][0]["net_amount"])) == Decimal("75.00")
    assert Decimal(str(db_inv["invoice_payments"][0]["refunded_amount"])) == Decimal("25.00")
    assert Decimal(str(db_inv["invoice_payments"][0]["net_amount"])) == Decimal("75.00")
