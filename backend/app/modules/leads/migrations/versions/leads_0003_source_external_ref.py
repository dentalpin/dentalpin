"""leads: where an enquiry came from, and the sender's reference (#1548).

The intake key is no longer only the website's: a phone assistant, a chat or
a call centre can hold it too. Two nullable columns on ``leads``:

* ``source`` — ``web`` | ``phone`` | ``chat`` | ``other``, as the sender
  declares it. Existing rows stay NULL ("not stated"): they were not all
  typed into the website form, the front desk creates leads by hand too, so
  backfilling ``web`` would invent a fact.
* ``external_ref`` — the sender's own id for the enquiry, unique per clinic
  when present, so a retry never creates a second lead.

Lives on the module's own branch (``leads``); only the first revision
carries ``branch_labels``, so both stay None here.

Revision ID: leads_0003
Revises: leads_0002
Create Date: 2026-12-22
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "leads_0003"
down_revision: str | None = "leads_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("leads", sa.Column("source", sa.String(length=16), nullable=True))
    op.add_column("leads", sa.Column("external_ref", sa.String(length=64), nullable=True))
    op.create_index(
        "uq_leads_external_ref",
        "leads",
        ["clinic_id", "external_ref"],
        unique=True,
        postgresql_where=sa.text("external_ref IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_leads_external_ref", table_name="leads")
    op.drop_column("leads", "external_ref")
    op.drop_column("leads", "source")
