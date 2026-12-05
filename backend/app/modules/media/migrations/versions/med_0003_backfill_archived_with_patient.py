"""Backfill the ``archived_with_patient`` flag on cascade-archived documents.

``patient.restored`` now re-activates only the documents carrying
``extra_data.archived_with_patient`` (set by the ``patient.archived``
cascade), so a document staff deleted stays deleted (#1471). Data only, no
schema change.

Rows archived before this revision carry no flag:

* archived documents of an **archived** patient get the flag, so restoring
  that patient brings them back as it did before. Documents deleted by hand
  before that patient was archived cannot be told apart and come back too,
  once, as before this fix;
* archived documents of an **active** patient can only be hand deletes (the
  old restore re-activated everything else), so they stay unflagged and stay
  deleted through any later archive + restore cycle.

Revision ID: med_0003
Revises: med_0002
Create Date: 2026-12-05

"""

from collections.abc import Sequence

from alembic import op

revision: str = "med_0003"
down_revision: str | None = "med_0002"
branch_labels: str | Sequence[str] | None = None
# Reads ``patients`` (no FK, so the depends_on guard can't see it).
depends_on: str | Sequence[str] | None = ("pat_0001",)

BACKFILL_SQL = """
UPDATE documents AS d
SET extra_data = COALESCE(d.extra_data, '{}'::jsonb)
    || '{"archived_with_patient": true}'::jsonb
FROM patients AS p
WHERE p.id = d.patient_id
  AND p.clinic_id = d.clinic_id
  AND p.status = 'archived'
  AND d.status = 'archived'
"""

UNFLAG_SQL = """
UPDATE documents
SET extra_data = extra_data - 'archived_with_patient'
WHERE extra_data ? 'archived_with_patient'
"""


def upgrade() -> None:
    op.execute(BACKFILL_SQL)


def downgrade() -> None:
    op.execute(UNFLAG_SQL)
