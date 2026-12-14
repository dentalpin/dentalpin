"""odontogram — add treatments.performed_recorded_by.

``performed_by`` can now be a professional other than the user who marked the
treatment performed (#1606). The recorder is kept in its own column so the
history can show both; the activity journal alone is not reachable from the
odontogram without a cross-module dependency.

Revision ID: odo_0003
Revises: odo_0002
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "odo_0003"
down_revision: str | None = "odo_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "treatments",
        sa.Column("performed_recorded_by", sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        "fk_treatments_performed_recorded_by_users",
        "treatments",
        "users",
        ["performed_recorded_by"],
        ["id"],
    )
    # Existing rows were recorded by the user stored as the performer.
    op.execute(
        "UPDATE treatments SET performed_recorded_by = performed_by WHERE performed_at IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_treatments_performed_recorded_by_users", "treatments", type_="foreignkey"
    )
    op.drop_column("treatments", "performed_recorded_by")
