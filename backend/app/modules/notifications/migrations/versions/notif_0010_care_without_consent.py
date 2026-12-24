"""Add care_without_consent flag to clinic_notification_settings."""

import sqlalchemy as sa

from alembic import op

revision = "notif_0010"
down_revision = "notif_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "clinic_notification_settings",
        sa.Column(
            "care_without_consent",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("clinic_notification_settings", "care_without_consent")
