"""Copilot write tools record the user who confirmed the action (#1745).

The copilot builds every ``AgentContext`` with ``supervisor_id`` set to the
confirming user. These tools passed ``None`` to the service instead, so the
audit columns stayed empty and a claim through ``update_staff_task_status``
left the task ``claimed`` with no assignee. The same actions through REST
record the user.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.agents import AgentContext, AgentMode
from app.core.agents.tools.registry import tool_registry
from app.core.auth.models import Clinic, User
from app.modules.contacts.models import Contact
from app.modules.expenses.models import Expense
from app.modules.expenses.tools import get_tools as expenses_tools
from app.modules.inventory.models import InventoryItem, StockMovement
from app.modules.inventory.schemas import InventoryItemCreate
from app.modules.inventory.service import InventoryService
from app.modules.inventory.tools import get_tools as inventory_tools
from app.modules.inventory_reorder.tools import get_all_tools as reorder_tools
from app.modules.lab_orders.models import LabOrder
from app.modules.lab_orders.tools import get_tools as lab_orders_tools
from app.modules.patients.models import Patient
from app.modules.purchase_orders.models import PurchaseOrder, PurchaseReceipt
from app.modules.purchase_orders.tools import get_all_tools as purchase_orders_tools
from app.modules.staff_tasks.models import StaffTask
from app.modules.staff_tasks.tools import get_tools as staff_tasks_tools
from app.modules.supplier_items.schemas import SupplierItemCreate
from app.modules.supplier_items.service import SupplierItemService
from app.modules.supplier_ratings.models import SupplierReview
from app.modules.supplier_ratings.tools import get_all_tools as supplier_ratings_tools
from app.modules.suppliers.schemas import SupplierCreate
from app.modules.suppliers.service import SupplierService


async def _me(db: AsyncSession) -> User:
    return (await db.execute(select(User).where(User.email == "test@example.com"))).scalar_one()


def _ctx(db: AsyncSession, clinic: Clinic, supervisor_id) -> AgentContext:
    return AgentContext(
        agent_id=uuid4(),
        session_id=uuid4(),
        clinic_id=clinic.id,
        mode=AgentMode.SUPERVISED,
        permissions=["*"],
        tools=tool_registry,
        db=db,
        supervisor_id=supervisor_id,
    )


async def _run(tools, tool_name: str, ctx: AgentContext, **args) -> dict:
    tool = next(t for t in tools() if t.name == tool_name)
    return await tool.handler(ctx, tool.parameters.model_validate(args))


async def _item(db: AsyncSession, clinic: Clinic, *, stock="0", min_quantity="0"):
    return await InventoryService.create_item(
        db,
        clinic.id,
        InventoryItemCreate(
            name=f"Item {uuid4().hex[:6]}",
            category="consumables",
            stock_quantity=Decimal(stock),
            min_quantity=Decimal(min_quantity),
        ),
        created_by=None,
    )


async def _supplier(db: AsyncSession, clinic: Clinic):
    _, supplier = await SupplierService.create_supplier(
        db, clinic.id, SupplierCreate(name=f"Acme {uuid4().hex[:6]}", lead_time_days=None)
    )
    return supplier


@pytest.mark.asyncio
async def test_staff_task_tools_record_and_assign_the_supervisor(
    db_session: AsyncSession, test_clinic: Clinic
):
    me = await _me(db_session)
    ctx = _ctx(db_session, test_clinic, me.id)
    created = await _run(staff_tasks_tools, "create_staff_task", ctx, title="Call the lab")
    await _run(
        staff_tasks_tools,
        "update_staff_task_status",
        ctx,
        task_id=created["id"],
        status="claimed",
    )
    task = await db_session.get(StaffTask, created["id"], populate_existing=True)
    assert task.status == "claimed"
    assert (task.created_by, task.assignee_id) == (me.id, me.id)


@pytest.mark.asyncio
async def test_inventory_tools_record_the_supervisor(db_session: AsyncSession, test_clinic: Clinic):
    me = await _me(db_session)
    ctx = _ctx(db_session, test_clinic, me.id)
    created = await _run(
        inventory_tools, "create_inventory_item", ctx, name="Gloves", stock_quantity="10"
    )
    await _run(
        inventory_tools,
        "adjust_inventory_stock",
        ctx,
        item_id=created["id"],
        delta="-2",
        reason="consumption",
    )
    item = await db_session.get(InventoryItem, created["id"])
    movements = (
        (
            await db_session.execute(
                select(StockMovement).where(StockMovement.inventory_item_id == item.id)
            )
        )
        .scalars()
        .all()
    )
    consumption_authors = [m.created_by for m in movements if m.reason == "consumption"]
    assert (item.created_by, consumption_authors) == (me.id, [me.id])


@pytest.mark.asyncio
async def test_lab_order_tool_records_the_supervisor(
    db_session: AsyncSession, test_clinic: Clinic, test_patient: Patient
):
    me = await _me(db_session)
    lab = Contact(clinic_id=test_clinic.id, name="Lab", contact_type="lab", is_active=True)
    db_session.add(lab)
    await db_session.commit()
    created = await _run(
        lab_orders_tools,
        "create_lab_order",
        _ctx(db_session, test_clinic, me.id),
        patient_id=str(test_patient.id),
        lab_contact_id=str(lab.id),
        work_type="crown",
        sent_date=date.today().isoformat(),
    )
    assert (await db_session.get(LabOrder, created["id"])).created_by == me.id


@pytest.mark.asyncio
async def test_expense_tool_records_the_supervisor(db_session: AsyncSession, test_clinic: Clinic):
    me = await _me(db_session)
    created = await _run(
        expenses_tools,
        "create_expense",
        _ctx(db_session, test_clinic, me.id),
        category="supplies",
        amount="12.50",
        expense_date=date.today().isoformat(),
    )
    assert (await db_session.get(Expense, created["id"])).created_by == me.id


@pytest.mark.asyncio
async def test_purchase_order_tools_record_the_supervisor(
    db_session: AsyncSession, test_clinic: Clinic
):
    me = await _me(db_session)
    ctx = _ctx(db_session, test_clinic, me.id)
    supplier = await _supplier(db_session, test_clinic)
    item = await _item(db_session, test_clinic)
    created = await _run(
        purchase_orders_tools,
        "create_purchase_order",
        ctx,
        supplier_id=str(supplier.id),
        line_item_ids=[str(item.id)],
        line_quantities=["5"],
    )
    await _run(
        purchase_orders_tools,
        "transition_purchase_order",
        ctx,
        order_id=created["id"],
        status="sent",
    )
    await _run(
        purchase_orders_tools,
        "receive_purchase_order",
        ctx,
        order_id=created["id"],
        line_ids=[str(created["lines"][0]["id"])],
        quantities=["5"],
    )
    order = await db_session.get(PurchaseOrder, created["id"])
    receipts = (
        (
            await db_session.execute(
                select(PurchaseReceipt).where(PurchaseReceipt.purchase_order_id == order.id)
            )
        )
        .scalars()
        .all()
    )
    assert order.created_by == me.id
    assert [r.received_by for r in receipts] == [me.id]


@pytest.mark.asyncio
async def test_reorder_tool_records_the_supervisor(db_session: AsyncSession, test_clinic: Clinic):
    me = await _me(db_session)
    supplier = await _supplier(db_session, test_clinic)
    item = await _item(db_session, test_clinic, stock="20", min_quantity="10")
    await SupplierItemService.create_link(
        db_session,
        test_clinic.id,
        SupplierItemCreate(
            supplier_id=supplier.id,
            inventory_item_id=item.id,
            supplier_sku="SKU-1",
            price=Decimal("3.00"),
        ),
    )
    # Usage in the 90-day window drops the item below its minimum.
    await InventoryService.adjust_stock(
        db_session, test_clinic.id, item.id, Decimal("-15"), reason="consumption"
    )
    result = await _run(
        reorder_tools,
        "generate_reorder_orders",
        _ctx(db_session, test_clinic, me.id),
        item_ids=[str(item.id)],
    )
    assert result["total"] == 1
    order = await db_session.get(PurchaseOrder, result["purchase_orders"][0]["id"])
    assert order.created_by == me.id


@pytest.mark.asyncio
async def test_supplier_review_tool_records_the_supervisor(
    db_session: AsyncSession, test_clinic: Clinic
):
    me = await _me(db_session)
    supplier = await _supplier(db_session, test_clinic)
    created = await _run(
        supplier_ratings_tools,
        "create_supplier_review",
        _ctx(db_session, test_clinic, me.id),
        supplier_id=str(supplier.id),
        score=4,
    )
    assert (await db_session.get(SupplierReview, created["id"])).created_by == me.id
