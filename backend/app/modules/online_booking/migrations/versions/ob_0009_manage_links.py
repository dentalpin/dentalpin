"""Patient cancel / change links in appointment emails (#1727)."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "ob_0009"
down_revision = "ob_0008"
branch_labels = None
depends_on = ("ag_0001",)


def upgrade() -> None:
    op.add_column(
        "online_booking_settings",
        sa.Column("manage_links_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "online_booking_settings",
        sa.Column("manage_min_notice_hours", sa.Integer(), nullable=False, server_default="24"),
    )
    op.create_check_constraint(
        "ck_ob_manage_notice",
        "online_booking_settings",
        "manage_min_notice_hours BETWEEN 0 AND 720",
    )
    op.add_column(
        "online_booking_requests",
        sa.Column(
            "replaces_appointment_id",
            UUID(as_uuid=True),
            sa.ForeignKey("appointments.id", ondelete="SET NULL"),
        ),
    )


def downgrade() -> None:
    op.drop_column("online_booking_requests", "replaces_appointment_id")
    op.drop_constraint("ck_ob_manage_notice", "online_booking_settings", type_="check")
    op.drop_column("online_booking_settings", "manage_min_notice_hours")
    op.drop_column("online_booking_settings", "manage_links_enabled")
