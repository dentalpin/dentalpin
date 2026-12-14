"""A quote line invoiced in parts adds up to the quote (issue #1563).

Each part gets its prorated share of the line's discount, rounded to the
cent; the part that invoices the last remaining units takes what is left of
the discount instead, so the cents of the earlier parts never drift.
VAT is 0 % in ``budget_clinic_setup``, so totals are the taxable bases.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from httpx import AsyncClient

from tests.modules.billing.helpers import accepted_budget, invoice_from_budget

B = "/api/v1/billing/invoices"


async def _quote(client: AsyncClient, h: dict, budget_id: str) -> dict:
    r = await client.get(f"/api/v1/budget/budgets/{budget_id}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def _series(client: AsyncClient, h: dict, setup: dict) -> None:
    r = await client.put(
        f"/api/v1/patients/{setup['patient_id']}", json={"billing_tax_id": "12345678Z"}, headers=h
    )
    assert r.status_code == 200, r.text
    for prefix, series_type in (("FAC", "invoice"), ("RECT", "credit_note")):
        r = await client.post(
            "/api/v1/billing/series",
            json={"prefix": prefix, "series_type": series_type, "is_default": True},
            headers=h,
        )
        assert r.status_code == 201, r.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("unit_price", "discounts", "quote_total"),
    [
        (None, {"line_discount": {"discount_type": "absolute", "discount_value": 10}}, "290.00"),
        (
            None,
            {"global_discount": {"global_discount_type": "absolute", "global_discount_value": 10}},
            "290.00",
        ),
        (
            "33.33",
            {
                "global_discount": {
                    "global_discount_type": "percentage",
                    "global_discount_value": 10,
                }
            },
            "89.99",
        ),
        (
            "33.33",
            {"line_discount": {"discount_type": "percentage", "discount_value": 10}},
            "89.99",
        ),
    ],
    ids=["line_absolute", "global_absolute", "global_percentage", "line_percentage"],
)
async def test_one_unit_at_a_time_adds_up_to_the_quote(
    client: AsyncClient,
    auth_headers: dict,
    budget_clinic_setup: dict,
    unit_price: str | None,
    discounts: dict,
    quote_total: str,
) -> None:
    budget_id, item_id = await accepted_budget(
        client, auth_headers, budget_clinic_setup, quantity=3, unit_price=unit_price, **discounts
    )
    quote = await _quote(client, auth_headers, budget_id)
    assert Decimal(quote["total"]) == Decimal(quote_total)

    parts = [
        await invoice_from_budget(client, auth_headers, budget_id, item_id, quantity=1)
        for _ in range(3)
    ]

    assert sum(Decimal(p["total_discount"]) for p in parts) == Decimal(quote["total_discount"])
    assert sum(Decimal(p["total"]) for p in parts) == Decimal(quote["total"])


@pytest.mark.asyncio
async def test_remainder_ignores_a_voided_part(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
) -> None:
    """10 € off 3 units: 3.33 + 3.33 + 3.34. A voided draft in between does not count."""
    budget_id, item_id = await accepted_budget(
        client,
        auth_headers,
        budget_clinic_setup,
        quantity=3,
        line_discount={"discount_type": "absolute", "discount_value": 10},
    )
    first = await invoice_from_budget(client, auth_headers, budget_id, item_id, quantity=1)
    dropped = await invoice_from_budget(client, auth_headers, budget_id, item_id, quantity=1)
    r = await client.post(f"{B}/{dropped['id']}/void", headers=auth_headers)
    assert r.status_code == 200, r.text
    second = await invoice_from_budget(client, auth_headers, budget_id, item_id, quantity=1)
    last = await invoice_from_budget(client, auth_headers, budget_id, item_id)

    assert [Decimal(p["items"][0]["discount_value"]) for p in (first, second, last)] == [
        Decimal("3.33"),
        Decimal("3.33"),
        Decimal("3.34"),
    ]
    assert sum(Decimal(p["total"]) for p in (first, second, last)) == Decimal("290.00")


@pytest.mark.asyncio
async def test_remainder_nets_a_credit_note(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
) -> None:
    """2 units invoiced (6.67 off) then 1 credited (3.34 back, rounded up, #1013):
    the units still invoiced carry 3.33, so the last two parts carry 6.67 together."""
    h = auth_headers
    await _series(client, h, budget_clinic_setup)
    budget_id, item_id = await accepted_budget(
        client,
        h,
        budget_clinic_setup,
        quantity=3,
        line_discount={"discount_type": "absolute", "discount_value": 10},
    )
    inv = await invoice_from_budget(client, h, budget_id, item_id, quantity=2)
    r = await client.post(f"{B}/{inv['id']}/issue", json={}, headers=h)
    assert r.status_code == 200, r.text
    r = await client.post(
        f"{B}/{inv['id']}/credit-note",
        json={"reason": "x", "items": [{"invoice_item_id": inv["items"][0]["id"], "quantity": 1}]},
        headers=h,
    )
    assert r.status_code == 201, r.text
    note = r.json()["data"]

    second = await invoice_from_budget(client, h, budget_id, item_id, quantity=1)
    last = await invoice_from_budget(client, h, budget_id, item_id)

    assert Decimal(last["items"][0]["discount_value"]) == Decimal("3.34")
    net = sum(Decimal(d["total"]) for d in (inv, note, second, last))
    assert net == Decimal("290.00")
