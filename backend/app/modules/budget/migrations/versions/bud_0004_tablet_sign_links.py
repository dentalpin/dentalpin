"""budget — add budget_tablet_sign_links table.

Single-use 30-minute bearer links for in-clinic tablet signing of quotes,
following the same hashed-token pattern as ``consent_signing_links``.

Revision ID: bud_0004
Revises: bud_0003
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "bud_0004"
down_revision: str | None = "bud_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "budget_tablet_sign_links",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "clinic_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("clinics.id"),
            nullable=False,
        ),
        sa.Column(
            "budget_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("budgets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("signer_name", sa.String(length=200), nullable=False),
        sa.Column("relationship_to_patient", sa.String(length=30), nullable=False),
        sa.Column("signer_id_document", sa.String(length=32), nullable=True),
        sa.Column(
            "locale",
            sa.String(length=10),
            nullable=False,
            server_default="es",
        ),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("token_hash", name="uq_budget_tablet_sign_links_token_hash"),
    )
    op.create_index(
        "idx_budget_tablet_sign_links_clinic",
        "budget_tablet_sign_links",
        ["clinic_id"],
    )
    op.create_index(
        "idx_budget_tablet_sign_links_budget",
        "budget_tablet_sign_links",
        ["budget_id"],
    )


def downgrade() -> None:
    op.drop_index("idx_budget_tablet_sign_links_budget", table_name="budget_tablet_sign_links")
    op.drop_index("idx_budget_tablet_sign_links_clinic", table_name="budget_tablet_sign_links")
    op.drop_table("budget_tablet_sign_links")
