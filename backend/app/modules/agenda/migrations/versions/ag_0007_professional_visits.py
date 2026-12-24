"""Add agenda_professional_visits table for specialist visit days.

Revision ID: ag_0007
Revises: ag_0006
Create Date: 2026-12-22

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "ag_0007"
down_revision: str | None = "ag_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agenda_professional_visits",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("clinic_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("visit_date", sa.Date(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=True),
        sa.Column("end_time", sa.Time(), nullable=True),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(start_time IS NULL AND end_time IS NULL) OR "
            "(start_time IS NOT NULL AND end_time IS NOT NULL AND end_time > start_time)",
            name="ck_agenda_professional_visits_time_range",
        ),
        sa.ForeignKeyConstraint(["clinic_id"], ["clinics.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "clinic_id",
            "user_id",
            "visit_date",
            name="uq_agenda_professional_visits_clinic_user_date",
        ),
    )
    op.create_index(
        op.f("ix_agenda_professional_visits_clinic_id"),
        "agenda_professional_visits",
        ["clinic_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_agenda_professional_visits_user_id"),
        "agenda_professional_visits",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_agenda_professional_visits_visit_date"),
        "agenda_professional_visits",
        ["visit_date"],
        unique=False,
    )
    op.create_index(
        "ix_agenda_professional_visits_clinic_date",
        "agenda_professional_visits",
        ["clinic_id", "visit_date"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_agenda_professional_visits_clinic_date",
        table_name="agenda_professional_visits",
    )
    op.drop_index(
        op.f("ix_agenda_professional_visits_visit_date"),
        table_name="agenda_professional_visits",
    )
    op.drop_index(
        op.f("ix_agenda_professional_visits_user_id"),
        table_name="agenda_professional_visits",
    )
    op.drop_index(
        op.f("ix_agenda_professional_visits_clinic_id"),
        table_name="agenda_professional_visits",
    )
    op.drop_table("agenda_professional_visits")
