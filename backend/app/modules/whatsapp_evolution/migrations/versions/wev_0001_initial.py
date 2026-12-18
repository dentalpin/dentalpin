"""whatsapp_evolution: initial schema.

One table (own Alembic branch ``whatsapp_evolution`` per ADR 0002, so
uninstall is branch-scoped and drops only this):
    - ``whatsapp_evolution_settings`` — per-clinic Evolution instance name
      + inbound webhook token.

Revision ID: wev_0001
Revises:
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "wev_0001"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = ("whatsapp_evolution",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "whatsapp_evolution_settings",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("clinic_id", sa.UUID(), nullable=False),
        sa.Column("instance_name", sa.String(100), nullable=False),
        sa.Column("webhook_token", sa.String(100), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("connected_number", sa.String(40), nullable=True),
        sa.Column("profile_name", sa.String(200), nullable=True),
        sa.Column("last_delivery_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["clinic_id"], ["clinics.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("clinic_id"),
        sa.UniqueConstraint("instance_name"),
        sa.UniqueConstraint("webhook_token"),
    )
    op.create_index(
        "idx_whatsapp_evolution_settings_clinic", "whatsapp_evolution_settings", ["clinic_id"]
    )


def downgrade() -> None:
    op.drop_index(
        "idx_whatsapp_evolution_settings_clinic", table_name="whatsapp_evolution_settings"
    )
    op.drop_table("whatsapp_evolution_settings")
