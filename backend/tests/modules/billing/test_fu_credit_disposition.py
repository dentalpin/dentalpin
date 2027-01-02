from decimal import Decimal

import pytest

from tests.modules.billing.test_payment_bridge import _draft_invoice, _issue, _pay_invoice


@pytest.mark.asyncio
async def test_credit_note_can_release_payment_on_account(
    client, auth_headers, test_clinic, test_patient, db_session
):
    invoice = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", None)
    from app.modules.billing.models import InvoiceSeries

    db_session.add(
        InvoiceSeries(
            clinic_id=test_clinic.id, prefix="RECT", series_type="credit_note", is_default=True
        )
    )
    await db_session.commit()
    await _issue(client, auth_headers, invoice.id)
    await _pay_invoice(client, auth_headers, invoice.id, "100.00")
    credit = await client.post(
        f"/api/v1/billing/invoices/{invoice.id}/credit-note",
        json={"reason": "Correction"},
        headers=auth_headers,
    )
    assert credit.status_code == 201, credit.text
    issued = await client.post(
        f"/api/v1/billing/invoices/{credit.json()['data']['id']}/issue",
        json={"payment_disposition": "keep_on_account"},
        headers=auth_headers,
    )
    assert issued.status_code == 200, issued.text
    original = await client.get(f"/api/v1/billing/invoices/{invoice.id}", headers=auth_headers)
    assert Decimal(str(original.json()["data"]["total_paid"])) == Decimal("0")
    next_invoice = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", None)
    candidates = await client.get(
        f"/api/v1/billing/invoices/{next_invoice.id}/on-account-candidates", headers=auth_headers
    )
    assert Decimal(str(candidates.json()["data"][0]["available"])) == Decimal("100")


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["leave", "refunded"])
async def test_credit_note_can_leave_link_unchanged(
    mode, client, auth_headers, test_clinic, test_patient, db_session
):
    from app.modules.billing.models import InvoiceSeries

    invoice = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", None)
    db_session.add(
        InvoiceSeries(
            clinic_id=test_clinic.id, prefix="RECT", series_type="credit_note", is_default=True
        )
    )
    await db_session.commit()
    await _issue(client, auth_headers, invoice.id)
    link = await _pay_invoice(client, auth_headers, invoice.id, "100.00")
    if mode == "refunded":
        refund = await client.post(
            f"/api/v1/payments/{link['payment_id']}/refunds",
            json={"amount": "30.00", "method": "cash", "reason_code": "other"},
            headers=auth_headers,
        )
        assert refund.status_code == 201
    credit = await client.post(
        f"/api/v1/billing/invoices/{invoice.id}/credit-note",
        json={"reason": "Correction"},
        headers=auth_headers,
    )
    assert credit.status_code == 201
    payload = {"payment_disposition": "keep_on_account"} if mode == "refunded" else {}
    issued = await client.post(
        f"/api/v1/billing/invoices/{credit.json()['data']['id']}/issue",
        json=payload,
        headers=auth_headers,
    )
    assert issued.status_code == 200, issued.text
    result = await client.get(
        f"/api/v1/billing/invoices/{invoice.id}/payments", headers=auth_headers
    )
    assert result.status_code == 200
    assert sum(Decimal(str(link["amount"])) for link in result.json()["data"]) == Decimal("100")


@pytest.mark.asyncio
async def test_credit_note_keep_requires_payments_permission(
    client, auth_headers, test_clinic, test_patient, db_session, monkeypatch
):
    from app.core.auth import rbac
    from app.modules.billing.models import InvoiceSeries

    invoice = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", None)
    db_session.add(
        InvoiceSeries(
            clinic_id=test_clinic.id, prefix="RECT", series_type="credit_note", is_default=True
        )
    )
    await db_session.commit()
    await _issue(client, auth_headers, invoice.id)
    credit = await client.post(
        f"/api/v1/billing/invoices/{invoice.id}/credit-note",
        json={"reason": "Correction"},
        headers=auth_headers,
    )
    assert credit.status_code == 201

    async def deny_payments(*args):
        return False

    monkeypatch.setattr(rbac, "has_permission_for", deny_payments)
    issued = await client.post(
        f"/api/v1/billing/invoices/{credit.json()['data']['id']}/issue",
        json={"payment_disposition": "keep_on_account"},
        headers=auth_headers,
    )
    assert issued.status_code == 403


@pytest.mark.asyncio
async def test_partial_credit_releases_only_rectified_amount(
    client, auth_headers, test_clinic, test_patient, db_session
):
    from sqlalchemy import select

    from app.modules.billing.models import InvoiceItem, InvoiceSeries

    invoice = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", None)
    item = await db_session.scalar(select(InvoiceItem).where(InvoiceItem.invoice_id == invoice.id))
    item.quantity = 5
    item.unit_price = Decimal("20")
    db_session.add(
        InvoiceSeries(
            clinic_id=test_clinic.id, prefix="RECT", series_type="credit_note", is_default=True
        )
    )
    await db_session.commit()
    await _issue(client, auth_headers, invoice.id)
    await _pay_invoice(client, auth_headers, invoice.id, "100.00")
    credit = await client.post(
        f"/api/v1/billing/invoices/{invoice.id}/credit-note",
        json={
            "reason": "Partial correction",
            "items": [{"invoice_item_id": str(item.id), "quantity": 2}],
        },
        headers=auth_headers,
    )
    assert credit.status_code == 201, credit.text
    issued = await client.post(
        f"/api/v1/billing/invoices/{credit.json()['data']['id']}/issue",
        json={"payment_disposition": "keep_on_account"},
        headers=auth_headers,
    )
    assert issued.status_code == 200, issued.text
    original = await client.get(f"/api/v1/billing/invoices/{invoice.id}", headers=auth_headers)
    assert Decimal(str(original.json()["data"]["total_paid"])) == Decimal("60")
    next_invoice = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", None)
    available = await client.get(
        f"/api/v1/billing/invoices/{next_invoice.id}/on-account-candidates", headers=auth_headers
    )
    assert Decimal(str(available.json()["data"][0]["available"])) == Decimal("40")


@pytest.mark.asyncio
async def test_credit_note_releases_budget_payment_without_double_counting(
    client, auth_headers, test_clinic, test_patient, db_session
):
    from app.modules.billing.models import InvoiceSeries
    from tests.modules.billing.test_payment_bridge import _budget, _pay

    budget = await _budget(db_session, test_clinic, test_patient, "100.00")
    invoice = await _draft_invoice(db_session, test_clinic, test_patient, "100.00", budget)
    db_session.add(
        InvoiceSeries(
            clinic_id=test_clinic.id, prefix="RECT", series_type="credit_note", is_default=True
        )
    )
    await db_session.commit()
    await _issue(client, auth_headers, invoice.id)
    payment = await _pay(
        client,
        auth_headers,
        test_patient.id,
        [{"target_type": "budget", "target_id": str(budget.id), "amount": "100.00"}],
    )
    credit = await client.post(
        f"/api/v1/billing/invoices/{invoice.id}/credit-note",
        json={"reason": "Correction"},
        headers=auth_headers,
    )
    assert credit.status_code == 201, credit.text
    issued = await client.post(
        f"/api/v1/billing/invoices/{credit.json()['data']['id']}/issue",
        json={"payment_disposition": "keep_on_account"},
        headers=auth_headers,
    )
    assert issued.status_code == 200, issued.text
    result = await client.get(f"/api/v1/payments/{payment['id']}", headers=auth_headers)
    assert result.json()["data"]["allocations"][0]["target_type"] == "on_account"
    original = await client.get(f"/api/v1/billing/invoices/{invoice.id}", headers=auth_headers)
    assert Decimal(str(original.json()["data"]["total_paid"])) == Decimal("0")
