"""purchase_orders agent tools: an agent can receive the order it looked up.

``receive_purchase_order`` takes the ids of the PO lines being delivered, but
the read/write tools returned each line without its ``id``. An agent could
only pass the inventory item id, which the service rejects with 400, so a
delivery could never be received through the copilot (#1664).
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.agents import AgentContext, AgentMode
from app.core.agents.tools.registry import tool_registry
from app.core.auth.models import Clinic
from app.modules.inventory.schemas import InventoryItemCreate
from app.modules.inventory.service import InventoryService
from app.modules.purchase_orders.tools import (
    CreatePurchaseOrderArgs,
    GetPurchaseOrderArgs,
    ListPurchaseOrdersArgs,
    ReceivePurchaseOrderArgs,
    TransitionPurchaseOrderArgs,
    get_all_tools,
)
from app.modules.suppliers.schemas import SupplierCreate
from app.modules.suppliers.service import SupplierService


def _ctx(db: AsyncSession, clinic: Clinic) -> AgentContext:
    return AgentContext(
        agent_id=uuid4(),
        session_id=uuid4(),
        clinic_id=clinic.id,
        mode=AgentMode.SUPERVISED,
        permissions=["purchase_orders.read", "purchase_orders.write"],
        tools=tool_registry,
        db=db,
    )


def _tool(name: str):
    tool = next((t for t in get_all_tools() if t.name == name), None)
    assert tool is not None, f"{name} is missing from the purchase_orders tool set"
    return tool


@pytest.mark.asyncio
async def test_agent_receives_order_with_line_ids_from_tools(
    db_session: AsyncSession, test_clinic: Clinic
):
    ctx = _ctx(db_session, test_clinic)
    supplier, _ = await SupplierService.create_supplier(
        db_session, test_clinic.id, SupplierCreate(name="Acme")
    )
    gloves = await InventoryService.create_item(
        db_session,
        test_clinic.id,
        InventoryItemCreate(name="Gloves", category="consumables"),
        created_by=None,
    )
    masks = await InventoryService.create_item(
        db_session,
        test_clinic.id,
        InventoryItemCreate(name="Masks", category="consumables"),
        created_by=None,
    )

    created = await _tool("create_purchase_order").handler(
        ctx,
        CreatePurchaseOrderArgs(
            supplier_id=supplier.id,
            line_item_ids=[gloves.id, masks.id],
            line_quantities=[Decimal("10"), Decimal("4")],
        ),
    )
    order_id = created["id"]
    assert all("id" in line for line in created["lines"])

    await _tool("transition_purchase_order").handler(
        ctx, TransitionPurchaseOrderArgs(order_id=order_id, status="sent")
    )

    got = await _tool("get_purchase_order").handler(ctx, GetPurchaseOrderArgs(order_id=order_id))
    listed = await _tool("list_purchase_orders").handler(ctx, ListPurchaseOrdersArgs())
    listed_order = next(o for o in listed["purchase_orders"] if o["id"] == order_id)

    by_item = {line["inventory_item_id"]: line for line in got["lines"]}
    assert set(by_item) == {gloves.id, masks.id}
    assert {line["id"] for line in listed_order["lines"]} == {line["id"] for line in got["lines"]}
    assert {line["id"] for line in created["lines"]} == {line["id"] for line in got["lines"]}

    # Partial delivery of the gloves line, using only what the tools returned.
    gloves_line = by_item[gloves.id]
    assert gloves_line["quantity_remaining"] == Decimal("10")
    received = await _tool("receive_purchase_order").handler(
        ctx,
        ReceivePurchaseOrderArgs(
            order_id=order_id, line_ids=[gloves_line["id"]], quantities=[Decimal("6")]
        ),
    )
    after = {line["inventory_item_id"]: line for line in received["lines"]}
    assert after[gloves.id]["quantity_received"] == Decimal("6")
    assert after[gloves.id]["quantity_remaining"] == Decimal("4")
    assert after[masks.id]["quantity_remaining"] == Decimal("4")
    assert received["status"] == "sent"  # partial receipt keeps the order open

    stock = (await InventoryService.get_item(db_session, test_clinic.id, gloves.id)).stock_quantity
    assert stock == Decimal("6")
