"""Add secondary phone contacts to patient demographics."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "pat_0004"
down_revision = "pat_0003"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("patients", sa.Column("secondary_phones", postgresql.JSONB(), nullable=True))


def downgrade():
    op.drop_column("patients", "secondary_phones")
