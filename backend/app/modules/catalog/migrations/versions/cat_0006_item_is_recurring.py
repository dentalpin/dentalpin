"""catalog: add is_recurring flag on treatment_catalog_items.

Marks recurring fee catalog items (e.g. orthodontic monthly fees) so the
treatment plan add-item flow can prefill the number of instalments (#1698).
Clinic-owned even on system items, keeping ``SYSTEM_ITEM_LOCKED_FIELDS`` intact.

Revision ID: cat_0006
Revises: cat_0005
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "cat_0006"
down_revision: str | None = "cat_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "treatment_catalog_items",
        sa.Column(
            "is_recurring",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("treatment_catalog_items", "is_recurring")
