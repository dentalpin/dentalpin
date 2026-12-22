"""Patient billing summary counts each quote number once (#1640).

Resend and duplicate create a new version with the same budget number.
"Total budgeted" (and its discount line) summed every version, so a quote
rejected as v1 and accepted as v2 showed twice its amount. The latest live
version stands for the quote; the work KPIs stay per accepted version.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from httpx import AsyncClient

from tests.modules.billing.helpers import accepted_budget


async def _patient_summary(client: AsyncClient, auth_headers: dict, patient_id: str) -> dict:
    r = await client.get(f"/api/v1/billing/patients/{patient_id}/summary", headers=auth_headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


async def _draft_with_line(client: AsyncClient, auth_headers: dict, setup: dict) -> str:
    r = await client.post(
        "/api/v1/budget/budgets",
        json={"patient_id": setup["patient_id"], "valid_from": "2024-01-01"},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    budget_id = r.json()["data"]["id"]
    r = await client.post(
        f"/api/v1/budget/budgets/{budget_id}/items",
        json={"catalog_item_id": setup["catalog_item_id"], "quantity": 1},
        headers=auth_headers,
    )
    assert r.status_code == 201, r.text
    return budget_id


@pytest.mark.asyncio
async def test_rejected_then_resent_and_accepted_counts_once(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
) -> None:
    """v1 rejected, v2 (resend) accepted: one 100 € quote, not 200 €."""
    v1 = await _draft_with_line(client, auth_headers, budget_clinic_setup)
    r = await client.post(
        f"/api/v1/budget/budgets/{v1}/send", headers=auth_headers, json={"send_method": "manual"}
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        f"/api/v1/budget/budgets/{v1}/reject", headers=auth_headers, json={"reason": "price"}
    )
    assert r.status_code == 200, r.text
    r = await client.post(f"/api/v1/budget/budgets/{v1}/resend", headers=auth_headers)
    assert r.status_code == 200, r.text
    v2 = r.json()["data"]
    assert v2["version"] == 2
    r = await client.post(
        f"/api/v1/budget/budgets/{v2['id']}/accept",
        headers=auth_headers,
        json={"signature": {"signed_by_name": "Test", "relationship_to_patient": "patient"}},
    )
    assert r.status_code == 200, r.text

    summary = await _patient_summary(client, auth_headers, budget_clinic_setup["patient_id"])
    assert Decimal(summary["total_budgeted"]) == Decimal("100.00")
    assert Decimal(summary["work_in_progress"]) == Decimal("100.00")


@pytest.mark.asyncio
async def test_duplicate_of_accepted_counts_once_and_keeps_work_in_progress(
    client: AsyncClient, auth_headers: dict, budget_clinic_setup: dict
) -> None:
    """A draft v2 duplicated from an accepted v1 does not double the total
    or its discount, and v1's accepted work stays in progress."""
    v1, _ = await accepted_budget(
        client,
        auth_headers,
        budget_clinic_setup,
        line_discount={"discount_type": "percentage", "discount_value": 10},
    )
    r = await client.post(f"/api/v1/budget/budgets/{v1}/duplicate", headers=auth_headers)
    assert r.status_code == 201, r.text
    v2 = r.json()["data"]
    assert v2["version"] == 2

    summary = await _patient_summary(client, auth_headers, budget_clinic_setup["patient_id"])
    assert Decimal(summary["total_budgeted"]) == Decimal("90.00")
    assert Decimal(summary["total_discount"]) == Decimal("10.00")
    assert Decimal(summary["work_in_progress"]) == Decimal("90.00")

    # Deleting the draft v2 makes v1 the latest live version again.
    r = await client.delete(f"/api/v1/budget/budgets/{v2['id']}", headers=auth_headers)
    assert r.status_code == 204, r.text
    summary = await _patient_summary(client, auth_headers, budget_clinic_setup["patient_id"])
    assert Decimal(summary["total_budgeted"]) == Decimal("90.00")
    assert Decimal(summary["total_discount"]) == Decimal("10.00")
