"""Record who accepted or rejected a request (handled history, #1615)."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision = "ob_0007"
down_revision = "ob_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "online_booking_requests",
        sa.Column("decided_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
    )


def downgrade() -> None:
    op.drop_column("online_booking_requests", "decided_by")
