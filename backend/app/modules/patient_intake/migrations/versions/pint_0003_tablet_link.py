"""Add the tablet link, mode and signing evidence to intake submissions."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "pint_0003"
down_revision = "pint_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "patient_intake_submissions", sa.Column("token_hash", sa.String(64), nullable=True)
    )
    op.add_column(
        "patient_intake_submissions",
        sa.Column("mode", sa.String(10), nullable=False, server_default="full"),
    )
    op.add_column("patient_intake_submissions", sa.Column("evidence", JSONB(), nullable=True))
    op.create_index(
        "ix_patient_intake_submissions_token_hash",
        "patient_intake_submissions",
        ["token_hash"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_patient_intake_submissions_token_hash", table_name="patient_intake_submissions"
    )
    op.drop_column("patient_intake_submissions", "evidence")
    op.drop_column("patient_intake_submissions", "mode")
    op.drop_column("patient_intake_submissions", "token_hash")
