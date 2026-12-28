"""A deactivated inventory item is not deducted, and is flagged in the list (#1930).

An item with stock history cannot be deleted (409), so the clinic
deactivates it. Its consumable links stay, but performing the treatment
must not write a consumption movement against it any more.
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.treatment_consumables.tools import (
    GetTreatmentConsumablesArgs,
    get_tools,
)
from tests.modules.treatment_consumables.test_consumption_reversal import (
    _crown,
    _ledger,
    _perform,
    _prep,
    _stock,
)


async def _deactivate(client: AsyncClient, h: dict, item_id: str) -> None:
    r = await client.delete(f"/api/v1/inventory/{item_id}", headers=h)
    assert r.status_code == 409, r.text  # initial stock is history
    r = await client.patch(f"/api/v1/inventory/{item_id}", headers=h, json={"is_active": False})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["is_active"] is False


@pytest.mark.asyncio
async def test_performing_does_not_deduct_a_deactivated_item(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict
):
    ctx, cat, item_id, link_id = await _prep(db_session, client, auth_headers)
    await _deactivate(client, auth_headers, item_id)

    tid = await _crown(client, auth_headers, ctx["patient_id"], cat, 17)
    await _perform(client, auth_headers, tid)

    assert await _stock(client, auth_headers, item_id) == Decimal("10")
    assert await _ledger(db_session, item_id, tid) == []

    # The link is kept, and undoing the treatment returns nothing.
    r = await client.get(
        "/api/v1/treatment_consumables/",
        headers=auth_headers,
        params={"catalog_item_id": cat["crown_id"]},
    )
    assert [x["id"] for x in r.json()["data"]] == [link_id]
    r = await client.delete(f"/api/v1/odontogram/treatments/{tid}", headers=auth_headers)
    assert r.status_code == 204, r.text
    assert await _stock(client, auth_headers, item_id) == Decimal("10")


@pytest.mark.asyncio
async def test_reactivated_item_is_deducted_again(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict
):
    ctx, cat, item_id, _ = await _prep(db_session, client, auth_headers)
    await _deactivate(client, auth_headers, item_id)
    r = await client.patch(
        f"/api/v1/inventory/{item_id}", headers=auth_headers, json={"is_active": True}
    )
    assert r.status_code == 200, r.text

    tid = await _crown(client, auth_headers, ctx["patient_id"], cat, 27)
    await _perform(client, auth_headers, tid)
    assert await _stock(client, auth_headers, item_id) == Decimal("9")


@pytest.mark.asyncio
async def test_list_and_copilot_tool_flag_a_deactivated_item(
    db_session: AsyncSession, client: AsyncClient, auth_headers: dict
):
    ctx, cat, item_id, _ = await _prep(db_session, client, auth_headers)

    async def _flags() -> tuple[list[bool], list[bool]]:
        r = await client.get(
            "/api/v1/treatment_consumables/",
            headers=auth_headers,
            params={"catalog_item_id": cat["crown_id"]},
        )
        assert r.status_code == 200, r.text
        listed = [x["item_is_active"] for x in r.json()["data"]]
        (tool,) = get_tools()
        out = await tool.handler(
            SimpleNamespace(db=db_session, clinic_id=UUID(ctx["clinic_id"])),
            GetTreatmentConsumablesArgs(treatment_id=UUID(cat["crown_id"])),
        )
        return listed, [c["item_is_active"] for c in out["consumables"]]

    assert await _flags() == ([True], [True])
    await _deactivate(client, auth_headers, item_id)
    db_session.expire_all()
    assert await _flags() == ([False], [False])
