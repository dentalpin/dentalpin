"""#1768: the copilot's list_inventory_items reaches every item.

Without ``search`` and ``page`` the tool only ever returned the first
``limit`` (max 100) items in name order, so an item past that cut had no
id the model could find — and no adjust_inventory_stock /
get_stock_movements call could reach it.
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.agents.guardrails import reset_counters
from app.core.agents.tools.registry import tool_registry
from app.core.auth.models import Clinic
from app.modules.inventory.schemas import InventoryItemCreate
from app.modules.inventory.service import InventoryService
from tests.test_module_tools import _ctx


@pytest.fixture(autouse=True)
def _fresh_counters():
    reset_counters()
    yield
    reset_counters()


async def _seed(db: AsyncSession, clinic_id) -> None:
    for i in range(24):
        await InventoryService.create_item(
            db, clinic_id, InventoryItemCreate(name=f"Item {i:03d}", category="consumables"), None
        )
    # Sorts after every "Item nnn" row, so it sits on the last page.
    await InventoryService.create_item(
        db, clinic_id, InventoryItemCreate(name="Zirconia blocks", category="consumables"), None
    )


@pytest.mark.asyncio
async def test_search_finds_an_item_past_the_first_page(
    db_session: AsyncSession, test_clinic: Clinic
) -> None:
    await _seed(db_session, test_clinic.id)
    ctx = await _ctx(db_session, test_clinic.id, ["inventory.read"])

    first = await tool_registry.call(ctx, "inventory.list_inventory_items", {"limit": 10})
    assert first.ok, first.error
    assert first.data["total"] == 25
    assert "Zirconia blocks" not in [i["name"] for i in first.data["items"]]

    found = await tool_registry.call(
        ctx, "inventory.list_inventory_items", {"search": "zirCONia", "limit": 10}
    )
    assert found.ok, found.error
    assert [i["name"] for i in found.data["items"]] == ["Zirconia blocks"]
    assert first.data["has_more"] is True
    assert found.data["total"] == 1
    assert found.data["has_more"] is False


@pytest.mark.asyncio
async def test_pages_walk_the_whole_list(db_session: AsyncSession, test_clinic: Clinic) -> None:
    await _seed(db_session, test_clinic.id)
    ctx = await _ctx(db_session, test_clinic.id, ["inventory.read"])

    pages = []
    for page in (1, 2, 3):
        res = await tool_registry.call(
            ctx, "inventory.list_inventory_items", {"limit": 10, "page": page}
        )
        assert res.ok, res.error
        pages.append(res.data)

    seen = [i["name"] for p in pages for i in p["items"]]
    assert len(set(seen)) == 25
    assert seen[-1] == "Zirconia blocks"
    assert [p["page"] for p in pages] == [1, 2, 3]
    assert [p["has_more"] for p in pages] == [True, True, False]
