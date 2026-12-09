"""inv_0003_reversible_consumption — a reverted treatment can deduct again (#1359).

The partial unique index ``uq_stock_movements_consumption_ref`` allowed one
``consumption`` row per (reference, item) for ever. A treatment deleted or set
back to planned now gets a reversing movement, and performing it again books a
second deduction under the same reference, which that index rejects.
Idempotency stays a check-then-act under the item row lock in
``InventoryService.apply_movement``; a plain index keeps the per-reference
lookups fast.

Downgrade restores the unique index; it fails while a reference owns two
consumption rows for the same item (a treatment performed, reverted and
performed again under this revision).
"""

from __future__ import annotations

from alembic import op

revision = "inv_0003"
down_revision = "inv_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("uq_stock_movements_consumption_ref", table_name="stock_movements")
    op.create_index(
        "ix_stock_movements_reference",
        "stock_movements",
        ["reference_type", "reference_id", "inventory_item_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_stock_movements_reference", table_name="stock_movements")
    op.create_index(
        "uq_stock_movements_consumption_ref",
        "stock_movements",
        ["reference_type", "reference_id", "inventory_item_id"],
        unique=True,
        postgresql_where="reason = 'consumption'",
    )
