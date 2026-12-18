"""Integration entry: request source, external reference and signing secret (#1548)."""

import sqlalchemy as sa

from alembic import op

revision = "ob_0008"
down_revision = "ob_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing requests all came from the public form: the default backfills them.
    op.add_column(
        "online_booking_requests",
        sa.Column("source", sa.String(16), nullable=False, server_default="web"),
    )
    op.create_check_constraint(
        "ck_ob_request_source",
        "online_booking_requests",
        "source IN ('web','phone','chat','other')",
    )
    op.add_column("online_booking_requests", sa.Column("external_ref", sa.String(64)))
    op.create_index(
        "uq_ob_request_external_ref",
        "online_booking_requests",
        ["clinic_id", "external_ref"],
        unique=True,
        postgresql_where=sa.text("external_ref IS NOT NULL"),
    )
    op.add_column("online_booking_settings", sa.Column("integration_secret_encrypted", sa.Text()))


def downgrade() -> None:
    op.drop_column("online_booking_settings", "integration_secret_encrypted")
    op.drop_index("uq_ob_request_external_ref", table_name="online_booking_requests")
    op.drop_column("online_booking_requests", "external_ref")
    op.drop_constraint("ck_ob_request_source", "online_booking_requests", type_="check")
    op.drop_column("online_booking_requests", "source")
