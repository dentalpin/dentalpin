"""Optional clinic branding, separate from frequently fetched clinic metadata."""

import sqlalchemy as sa

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "clinic_branding",
        sa.Column(
            "clinic_id",
            sa.Uuid(),
            sa.ForeignKey("clinics.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("accent_color", sa.String(7)),
        sa.Column("logo_data", sa.LargeBinary()),
    )


def downgrade() -> None:
    op.drop_table("clinic_branding")
