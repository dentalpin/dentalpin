"""inventory_reorder: suggestion math, sourcing, on-order, generation, isolation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth.models import Clinic
from app.modules.inventory.models import StockMovement
from app.modules.inventory.schemas import InventoryItemCreate, InventoryItemUpdate
from app.modules.inventory.service import InventoryService
from app.modules.inventory_reorder.service import ReorderService
from app.modules.purchase_orders.schemas import PurchaseOrderCreate, PurchaseOrderLineCreate
from app.modules.purchase_orders.service import PurchaseOrderService
from app.modules.supplier_items.schemas import SupplierItemCreate
from app.modules.supplier_items.service import SupplierItemService
from app.modules.suppliers.schemas import SupplierCreate
from app.modules.suppliers.service import SupplierService


async def _make_supplier(
    db: AsyncSession,
    clinic_id,
    *,
    name="Acme Supplies",
    preferred=False,
    lead_time=5,
) -> tuple:
    return await SupplierService.create_supplier(
        db,
        clinic_id,
        SupplierCreate(
            name=name,
            payment_terms="NET30",
            lead_time_days=lead_time,
            is_preferred=preferred,
        ),
    )


async def _make_item(
    db: AsyncSession, clinic_id, *, name="Gloves", stock=0, min_quantity=0, active=True
) -> object:
    return await InventoryService.create_item(
        db,
        clinic_id,
        InventoryItemCreate(
            name=name,
            category="consumables",
            unit="units",
            stock_quantity=Decimal(stock),
            min_quantity=Decimal(min_quantity),
            unit_cost=Decimal("2.50"),
        ),
        created_by=None,
    )


async def _make_link(db, clinic_id, supplier_id, item_id, *, price="3.00") -> object:
    link, _, _ = await SupplierItemService.create_link(
        db,
        clinic_id,
        SupplierItemCreate(
            supplier_id=supplier_id,
            inventory_item_id=item_id,
            supplier_sku="SKU-1",
            price=Decimal(price),
        ),
    )
    return link


async def _add_consumption(
    db: AsyncSession, clinic_id, item_id, qty: int | Decimal, days_ago: int
) -> None:
    """Append a past consumption movement directly to the ledger."""
    db.add(
        StockMovement(
            clinic_id=clinic_id,
            inventory_item_id=item_id,
            delta=-Decimal(qty),
            reason="consumption",
            reference_type="treatment_performance",
            reference_id=uuid4(),
            created_at=datetime.now(UTC) - timedelta(days=days_ago),
        )
    )
    await db.commit()


async def _suggestions(db: AsyncSession, clinic_id) -> dict:
    return {
        s["inventory_item_id"]: s for s in await ReorderService.compute_suggestions(db, clinic_id)
    }


async def _open_order(db, clinic_id, supplier_id, item_id, qty=10) -> object:
    return await PurchaseOrderService.create_order(
        db,
        clinic_id,
        PurchaseOrderCreate(
            supplier_id=supplier_id,
            notes="Open reorder",
            lines=[
                PurchaseOrderLineCreate(inventory_item_id=item_id, quantity_ordered=Decimal(qty))
            ],
        ),
        created_by=None,
    )


@pytest.mark.asyncio
async def test_suggestion_math(db_session: AsyncSession, test_clinic: Clinic):
    _, supplier = await _make_supplier(db_session, test_clinic.id, lead_time=5)
    item = await _make_item(db_session, test_clinic.id, name="Gloves", stock=0)
    await _make_link(db_session, test_clinic.id, supplier.id, item.id)

    # 30 units consumed over the last 90 days -> daily_usage 0.33,
    # reorder_point ceil(0.33 * 5) = ceil(1.65) = 2, stock 0 < 2 ->
    # suggest up to reorder_point + 30 days cover: 2 + ceil(9.9) = 12.
    for days_ago, qty in ((2, 10), (20, 10), (60, 10)):
        await _add_consumption(db_session, test_clinic.id, item.id, qty, days_ago)

    suggestions = await _suggestions(db_session, test_clinic.id)
    suggestion = suggestions[item.id]
    assert suggestion["usage_90d"] == Decimal("30")
    assert suggestion["daily_usage"] == Decimal("0.33")
    assert suggestion["lead_time_days"] == 5
    assert suggestion["reorder_point"] == Decimal("2")
    assert suggestion["stock_quantity"] == Decimal("0")
    assert suggestion["on_order"] == Decimal("0")
    assert suggestion["suggested_quantity"] == Decimal("12")
    assert suggestion["supplier_id"] == supplier.id
    assert suggestion["supplier_name"] == "Acme Supplies"
    assert suggestion["unit_price"] == Decimal("3.00")


@pytest.mark.asyncio
async def test_preferred_supplier_wins_over_first_link(
    db_session: AsyncSession, test_clinic: Clinic
):
    _, regular = await _make_supplier(db_session, test_clinic.id, name="Regular Supplies")
    _, preferred = await _make_supplier(
        db_session, test_clinic.id, name="Preferred Supplies", preferred=True
    )
    item = await _make_item(db_session, test_clinic.id)
    # Linked first to the non-preferred supplier, then the preferred one.
    await _make_link(db_session, test_clinic.id, regular.id, item.id, price="8.00")
    await _make_link(db_session, test_clinic.id, preferred.id, item.id, price="5.50")
    await _add_consumption(db_session, test_clinic.id, item.id, 45, 10)

    suggestions = await _suggestions(db_session, test_clinic.id)
    suggestion = suggestions[item.id]
    assert suggestion["supplier_id"] == preferred.id
    assert suggestion["supplier_name"] == "Preferred Supplies"
    assert suggestion["unit_price"] == Decimal("5.50")


@pytest.mark.asyncio
async def test_on_order_reduces_suggestion(db_session: AsyncSession, test_clinic: Clinic):
    _, supplier = await _make_supplier(db_session, test_clinic.id, lead_time=5)
    item = await _make_item(db_session, test_clinic.id, stock=0)
    await _make_link(db_session, test_clinic.id, supplier.id, item.id)
    await _add_consumption(db_session, test_clinic.id, item.id, 30, 5)

    # Nothing on order -> reorder_point 2, suggestion 2 + 10 cover = 12.
    before = await _suggestions(db_session, test_clinic.id)
    assert before[item.id]["suggested_quantity"] == Decimal("12")

    # A draft PO for 3 lifts stock_quantity+on_order past the reorder point.
    await _open_order(db_session, test_clinic.id, supplier.id, item.id, qty=3)
    after = await _suggestions(db_session, test_clinic.id)
    assert item.id not in after


@pytest.mark.asyncio
async def test_exclusions(db_session: AsyncSession, test_clinic: Clinic):
    _, supplier = await _make_supplier(db_session, test_clinic.id, lead_time=5)
    no_usage = await _make_item(db_session, test_clinic.id, name="No usage", stock=0)
    await _make_link(db_session, test_clinic.id, supplier.id, no_usage.id)
    no_link = await _make_item(db_session, test_clinic.id, name="No link", stock=0)
    await _add_consumption(db_session, test_clinic.id, no_link.id, 100, 5)
    inactive = await _make_item(db_session, test_clinic.id, name="Inactive", stock=0)
    # Linked while active, deactivated afterwards: an inactive item takes no new link.
    await _make_link(db_session, test_clinic.id, supplier.id, inactive.id)
    await InventoryService.update_item(
        db_session, test_clinic.id, inactive.id, InventoryItemUpdate(is_active=False)
    )
    await _add_consumption(db_session, test_clinic.id, inactive.id, 100, 5)
    _, no_lead = await _make_supplier(db_session, test_clinic.id, name="No Lead", lead_time=None)
    no_lead_item = await _make_item(db_session, test_clinic.id, name="No lead time", stock=0)
    await _make_link(db_session, test_clinic.id, no_lead.id, no_lead_item.id)
    await _add_consumption(db_session, test_clinic.id, no_lead_item.id, 100, 5)

    suggestions = await _suggestions(db_session, test_clinic.id)
    assert no_usage.id not in suggestions  # no demand
    assert no_link.id not in suggestions  # no sourcing link
    assert inactive.id not in suggestions  # not active
    assert no_lead_item.id not in suggestions  # lead_time None -> reorder_point 0


@pytest.mark.asyncio
async def test_min_quantity_floors_reorder_point(db_session: AsyncSession, test_clinic: Clinic):
    """The clinic's low-stock threshold is the reorder point when it beats lead-time demand."""
    _, supplier = await _make_supplier(db_session, test_clinic.id, lead_time=None)
    item = await _make_item(db_session, test_clinic.id, name="Masks", stock=5, min_quantity=20)
    await _make_link(db_session, test_clinic.id, supplier.id, item.id)
    # 90 units / 90 days -> daily_usage 1; no lead time -> demand 0 -> point = min 20.
    await _add_consumption(db_session, test_clinic.id, item.id, 90, 3)

    suggestion = (await _suggestions(db_session, test_clinic.id))[item.id]
    assert suggestion["reorder_point"] == Decimal("20")
    assert suggestion["suggested_quantity"] == Decimal("45")  # 20 + 30 cover - 5 stock

    # Above the reorder point -> no suggestion.
    await InventoryService.update_item(
        db_session, test_clinic.id, item.id, InventoryItemUpdate(stock_quantity=Decimal("21"))
    )
    assert item.id not in await _suggestions(db_session, test_clinic.id)


@pytest.mark.asyncio
async def test_stock_correction_is_not_usage(db_session: AsyncSession, test_clinic: Clinic):
    """A PATCHed stock fix is not demand; consumption and manual adjustments are (#1360)."""
    _, supplier = await _make_supplier(db_session, test_clinic.id, lead_time=7)
    # Opening stock typed as 1000 instead of 60, fixed through PATCH (-940 correction).
    item = await _make_item(db_session, test_clinic.id, name="Gloves", stock=1000, min_quantity=20)
    await _make_link(db_session, test_clinic.id, supplier.id, item.id)
    await InventoryService.update_item(
        db_session, test_clinic.id, item.id, InventoryItemUpdate(stock_quantity=Decimal("60"))
    )
    await InventoryService.adjust_stock(
        db_session, test_clinic.id, item.id, Decimal("-45"), reason="consumption"
    )
    await InventoryService.adjust_stock(
        db_session, test_clinic.id, item.id, Decimal("-9"), reason="adjustment"
    )

    # usage 45 + 9 = 54 -> daily 0.60; point max(20, ceil(0.60 * 7)) = 20;
    # stock 6 -> suggest 20 + ceil(0.60 * 30) - 6 = 32.
    suggestion = (await _suggestions(db_session, test_clinic.id))[item.id]
    assert suggestion["usage_90d"] == Decimal("54")
    assert suggestion["daily_usage"] == Decimal("0.60")
    assert suggestion["stock_quantity"] == Decimal("6")
    assert suggestion["reorder_point"] == Decimal("20")
    assert suggestion["suggested_quantity"] == Decimal("32")


@pytest.mark.asyncio
async def test_undone_treatment_consumption_is_not_usage(
    db_session: AsyncSession, test_clinic: Clinic
):
    """A deduction put back by an undone treatment is not demand (#1666).

    A positive PATCH correction (stock counted up) offsets nothing, and a
    reversal whose deduction is older than the window does not cancel
    newer real usage.
    """
    _, supplier = await _make_supplier(db_session, test_clinic.id, lead_time=0)
    item = await _make_item(db_session, test_clinic.id, name="Zirconia", stock=50, min_quantity=50)
    await _make_link(db_session, test_clinic.id, supplier.id, item.id)

    async def perform(treatment_id):
        await InventoryService.apply_consumption(
            db_session,
            clinic_id=test_clinic.id,
            links=[(item.id, Decimal("10"))],
            treatment_reference_id=treatment_id,
            actor_id=None,
        )
        await db_session.commit()

    async def undo(treatment_id):
        await InventoryService.reverse_consumption(
            db_session, clinic_id=test_clinic.id, treatment_reference_id=treatment_id, actor_id=None
        )
        await db_session.commit()

    # Three crowns performed by mistake and undone; one of them twice.
    twice = uuid4()
    for treatment_id in (uuid4(), uuid4(), twice, twice):
        await perform(treatment_id)
        await undo(treatment_id)
    # One crown really done: 10 units of demand.
    await perform(uuid4())
    # Stock counted up by 5 through PATCH: a correction, not negative usage.
    await InventoryService.update_item(
        db_session, test_clinic.id, item.id, InventoryItemUpdate(stock_quantity=Decimal("45"))
    )
    # A deduction from before the window, undone today: neither side counts.
    old = uuid4()
    await perform(old)
    await db_session.execute(
        update(StockMovement)
        .where(StockMovement.reference_id == old)
        .values(created_at=datetime.now(UTC) - timedelta(days=100))
    )
    await db_session.commit()
    await undo(old)

    # usage 10 -> daily 0.11; point max(50, 0) = 50; stock 45 ->
    # suggest 50 + ceil(0.11 * 30) - 45 = 9.
    suggestion = (await _suggestions(db_session, test_clinic.id))[item.id]
    assert suggestion["usage_90d"] == Decimal("10")
    assert suggestion["daily_usage"] == Decimal("0.11")
    assert suggestion["stock_quantity"] == Decimal("45")
    assert suggestion["suggested_quantity"] == Decimal("9")


@pytest.mark.asyncio
async def test_undone_treatment_alone_gives_no_suggestion(
    db_session: AsyncSession, test_clinic: Clinic
):
    """Only performed-then-undone treatments: no demand, no suggestion (#1666)."""
    _, supplier = await _make_supplier(db_session, test_clinic.id, lead_time=0)
    item = await _make_item(db_session, test_clinic.id, name="Zirconia", stock=50, min_quantity=50)
    await _make_link(db_session, test_clinic.id, supplier.id, item.id)
    for _ in range(3):
        treatment_id = uuid4()
        await InventoryService.apply_consumption(
            db_session,
            clinic_id=test_clinic.id,
            links=[(item.id, Decimal("10"))],
            treatment_reference_id=treatment_id,
            actor_id=None,
        )
        await InventoryService.reverse_consumption(
            db_session, clinic_id=test_clinic.id, treatment_reference_id=treatment_id, actor_id=None
        )
        await db_session.commit()

    assert item.id not in await _suggestions(db_session, test_clinic.id)


@pytest.mark.asyncio
async def test_stock_at_reorder_point_is_suggested(db_session: AsyncSession, test_clinic: Clinic):
    """Stock exactly at min_quantity is low stock in inventory, so reorder suggests it (#1361)."""
    _, supplier = await _make_supplier(db_session, test_clinic.id, lead_time=None)
    item = await _make_item(
        db_session, test_clinic.id, name="Anesthetic", stock=10, min_quantity=10
    )
    await _make_link(db_session, test_clinic.id, supplier.id, item.id)
    await _add_consumption(db_session, test_clinic.id, item.id, 90, 3)
    assert item.is_low_stock

    suggestion = (await _suggestions(db_session, test_clinic.id))[item.id]
    assert suggestion["reorder_point"] == Decimal("10")
    assert suggestion["suggested_quantity"] == Decimal("30")  # 10 + 30 cover - 10 stock

    # Stock plus open orders exactly at the point counts the same way.
    other = await _make_item(db_session, test_clinic.id, name="Gauze", stock=6, min_quantity=10)
    await _make_link(db_session, test_clinic.id, supplier.id, other.id)
    await _add_consumption(db_session, test_clinic.id, other.id, 90, 3)
    await _open_order(db_session, test_clinic.id, supplier.id, other.id, qty=4)
    suggestion = (await _suggestions(db_session, test_clinic.id))[other.id]
    assert suggestion["on_order"] == Decimal("4")
    assert suggestion["suggested_quantity"] == Decimal("30")  # 10 + 30 cover - (6 + 4)


@pytest.mark.asyncio
async def test_at_point_without_cover_is_not_suggested(
    db_session: AsyncSession, test_clinic: Clinic
):
    """At the point with usage that rounds to no cover would suggest 0: skipped."""
    _, supplier = await _make_supplier(db_session, test_clinic.id, lead_time=None)
    item = await _make_item(db_session, test_clinic.id, name="Etchant", stock=5, min_quantity=5)
    await _make_link(db_session, test_clinic.id, supplier.id, item.id)
    # 0.4 / 90 days -> daily_usage 0.00 -> cover 0 -> suggested 5 + 0 - 5 = 0.
    await _add_consumption(db_session, test_clinic.id, item.id, Decimal("0.4"), 3)
    assert item.id not in await _suggestions(db_session, test_clinic.id)


@pytest.mark.asyncio
async def test_inactive_link_excluded_from_sourcing(db_session: AsyncSession, test_clinic: Clinic):
    _, supplier = await _make_supplier(db_session, test_clinic.id, lead_time=5)
    item = await _make_item(db_session, test_clinic.id, name="Delisted", stock=0)
    link = await _make_link(db_session, test_clinic.id, supplier.id, item.id)
    await _add_consumption(db_session, test_clinic.id, item.id, 100, 5)
    assert item.id in await _suggestions(db_session, test_clinic.id)

    # Delist the vendor link (revive-on-relink soft-delete) → no sourcing.
    link.is_active = False
    await db_session.commit()
    assert item.id not in await _suggestions(db_session, test_clinic.id)


@pytest.mark.asyncio
async def test_cross_clinic_isolation(db_session: AsyncSession, test_clinic: Clinic):
    other_clinic = Clinic(
        id=uuid4(),
        name="Other Clinic",
        tax_id="B99999991",
        address={"street": "Calle Otra", "city": "Madrid"},
        settings={"slot_duration_min": 15},
    )
    db_session.add(other_clinic)
    await db_session.commit()

    _, foreign_supplier = await _make_supplier(db_session, other_clinic.id, name="Foreign Supplier")
    foreign_item = await _make_item(db_session, other_clinic.id, name="Foreign Item", stock=0)
    await _make_link(db_session, other_clinic.id, foreign_supplier.id, foreign_item.id)
    await _add_consumption(db_session, other_clinic.id, foreign_item.id, 500, 5)
    await _open_order(db_session, other_clinic.id, foreign_supplier.id, foreign_item.id, qty=200)

    suggestions = await _suggestions(db_session, test_clinic.id)
    assert foreign_item.id not in suggestions
    assert suggestions == {}


@pytest.mark.asyncio
async def test_generate_orders_groups_one_po_per_supplier(
    db_session: AsyncSession, test_clinic: Clinic
):
    _, supplier_a = await _make_supplier(db_session, test_clinic.id, name="Supplier A")
    _, supplier_b = await _make_supplier(db_session, test_clinic.id, name="Supplier B")
    item_a = await _make_item(db_session, test_clinic.id, name="Item A", stock=0)
    item_b = await _make_item(db_session, test_clinic.id, name="Item B", stock=0)
    item_c = await _make_item(db_session, test_clinic.id, name="Item C", stock=0)
    await _make_link(db_session, test_clinic.id, supplier_a.id, item_a.id)
    await _make_link(db_session, test_clinic.id, supplier_a.id, item_b.id)
    await _make_link(db_session, test_clinic.id, supplier_b.id, item_c.id)
    for item in (item_a, item_b, item_c):
        await _add_consumption(db_session, test_clinic.id, item.id, 45, 10)

    orders = await ReorderService.generate_orders(
        db_session, test_clinic.id, [item_a.id, item_b.id, item_c.id], created_by=None
    )
    assert len(orders) == 2
    by_supplier = {o["supplier_id"]: o for o in orders}
    assert set(by_supplier) == {supplier_a.id, supplier_b.id}
    assert {line["item_name"] for line in by_supplier[supplier_a.id]["lines"]} == {
        "Item A",
        "Item B",
    }
    assert {line["item_name"] for line in by_supplier[supplier_b.id]["lines"]} == {"Item C"}
    # All orders start as drafts, 201-able.
    assert all(o["status"] == "draft" for o in orders)
    # The generated POs count as on-order on a re-run.
    remaining = await _suggestions(db_session, test_clinic.id)
    assert item_a.id not in remaining and item_c.id not in remaining


@pytest.mark.asyncio
async def test_generate_orders_leave_notes_empty(db_session: AsyncSession, test_clinic: Clinic):
    """Generated drafts carry no notes (#1770).

    Notes print on the supplier PDF under the translated "Notes" heading as
    the clinic's own remark; a fixed English "Reorder suggestions" went out
    to Spanish, German or Hungarian suppliers as it was.
    """
    from app.modules.purchase_orders.pdf import PurchaseOrderPDFService

    _, supplier = await _make_supplier(db_session, test_clinic.id)
    item = await _make_item(db_session, test_clinic.id, name="Guantes", stock=0)
    await _make_link(db_session, test_clinic.id, supplier.id, item.id)
    await _add_consumption(db_session, test_clinic.id, item.id, 45, 10)

    [order] = await ReorderService.generate_orders(
        db_session, test_clinic.id, [item.id], created_by=None
    )
    assert order["notes"] is None
    html = PurchaseOrderPDFService._generate_html(order, test_clinic, "es")
    assert 'class="notes-section"' not in html


@pytest.mark.asyncio
async def test_generate_orders_ignores_a_repeated_item_id(
    db_session: AsyncSession, test_clinic: Clinic
):
    """A repeated id is one line, not a half-done run (#992).

    ``create_order`` commits each supplier's PO and refuses duplicate lines,
    so [A (supplier 1), B (supplier 2), B] committed supplier 1's draft and
    then answered 400; the retry then failed too, since A was on order.
    """
    from sqlalchemy import func, select

    from app.modules.purchase_orders.models import PurchaseOrder

    _, supplier_a = await _make_supplier(db_session, test_clinic.id, name="Supplier A")
    _, supplier_b = await _make_supplier(db_session, test_clinic.id, name="Supplier B")
    item_a = await _make_item(db_session, test_clinic.id, name="Item A", stock=0)
    item_b = await _make_item(db_session, test_clinic.id, name="Item B", stock=0)
    await _make_link(db_session, test_clinic.id, supplier_a.id, item_a.id)
    await _make_link(db_session, test_clinic.id, supplier_b.id, item_b.id)
    for item in (item_a, item_b):
        await _add_consumption(db_session, test_clinic.id, item.id, 45, 10)
    clinic_id, a_id, b_id = test_clinic.id, item_a.id, item_b.id

    orders = await ReorderService.generate_orders(
        db_session, clinic_id, [a_id, b_id, b_id], created_by=None
    )
    assert len(orders) == 2
    assert sorted(len(o["lines"]) for o in orders) == [1, 1]
    stored = await db_session.scalar(
        select(func.count()).select_from(PurchaseOrder).where(PurchaseOrder.clinic_id == clinic_id)
    )
    assert stored == 2


@pytest.mark.asyncio
async def test_generate_orders_400_on_unsuggested_item(
    db_session: AsyncSession, test_clinic: Clinic
):
    _, supplier = await _make_supplier(db_session, test_clinic.id)
    item = await _make_item(db_session, test_clinic.id, name="No demand", stock=0)
    await _make_link(db_session, test_clinic.id, supplier.id, item.id)

    with pytest.raises(HTTPException) as exc:
        await ReorderService.generate_orders(db_session, test_clinic.id, [item.id], created_by=None)
    assert exc.value.status_code == 400
