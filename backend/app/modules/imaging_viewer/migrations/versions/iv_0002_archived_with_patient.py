"""imaging_viewer: ``archived_with_patient`` marker on studies and annotations.

``patient.restored`` now re-activates only the studies and annotations the
``patient.archived`` cascade archived, so rows staff archived by hand stay
archived (#1528). Neither table has a free-form column to carry the marker
(media uses ``documents.extra_data``, #1471), so it is a boolean column.

Rows archived before this revision carry no marker:

* archived studies of an **archived** patient get it, unless their document
  is a hand delete (archived without media's ``archived_with_patient``
  flag): restoring that patient brings them back, and their archived
  annotations with them. Studies or annotations archived by hand before
  that patient was archived cannot be told apart and come back too, once;
* archived rows of an **active** patient were never part of a cascade that
  is still pending, so they stay unmarked.

Revision ID: iv_0002
Revises: iv_0001
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "iv_0002"
down_revision: str | None = "iv_0001"
branch_labels: str | Sequence[str] | None = None
# The backfill reads ``patients`` and media's ``archived_with_patient`` flag
# (med_0003); no FK, so the depends_on guard can't see either.
depends_on: str | Sequence[str] | None = ("pat_0001", "med_0003")

BACKFILL_STUDIES_SQL = """
UPDATE imaging_studies AS s
SET archived_with_patient = true
FROM patients AS p, documents AS d
WHERE p.id = s.patient_id
  AND p.clinic_id = s.clinic_id
  AND p.status = 'archived'
  AND d.id = s.document_id
  AND d.clinic_id = s.clinic_id
  AND s.status = 'archived'
  AND (d.status = 'active' OR COALESCE(d.extra_data ? 'archived_with_patient', false))
"""

BACKFILL_ANNOTATIONS_SQL = """
UPDATE imaging_annotations AS a
SET archived_with_patient = true
FROM imaging_studies AS s
WHERE s.id = a.study_id
  AND s.clinic_id = a.clinic_id
  AND s.archived_with_patient
  AND a.status = 'archived'
"""


def upgrade() -> None:
    for table in ("imaging_studies", "imaging_annotations"):
        op.add_column(
            table,
            sa.Column(
                "archived_with_patient",
                sa.Boolean(),
                server_default=sa.false(),
                nullable=False,
            ),
        )
    op.execute(BACKFILL_STUDIES_SQL)
    op.execute(BACKFILL_ANNOTATIONS_SQL)


def downgrade() -> None:
    op.drop_column("imaging_annotations", "archived_with_patient")
    op.drop_column("imaging_studies", "archived_with_patient")
