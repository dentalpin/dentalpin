"""recalls: ``status_before_archive`` marker on recalls.

``patient.archived`` parks a patient's active recalls in ``needs_review``;
``patient.restored`` now puts back the status each one had, and only on the
recalls the archive parked, so a recall staff or the leads routing left in
``needs_review`` stays there (#1573). ``recalls`` has no free-form column to
carry the marker, so it is a nullable string column.

Recalls parked before this revision carry no marker:

* ``needs_review`` recalls of an **archived** patient who is not
  do-not-contact get one (leads routes a do-not-contact patient's enquiry
  to ``needs_review`` on purpose). The previous status is not stored
  anywhere, so it is inferred: ``contacted_scheduled`` when the recall is
  still linked to an appointment, ``contacted_no_answer`` when it has
  contact attempts, ``pending`` otherwise. A recall set to
  ``needs_review`` by hand before that patient was archived cannot be told
  apart and comes back too, once;
* ``needs_review`` recalls of an **active** patient stay unmarked: the
  demo seed and the leads routing set that status by hand, so they cannot
  be told apart from a recall an earlier restore left behind.

Revision ID: rec_0002
Revises: rec_0001
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "rec_0002"
down_revision: str | None = "rec_0001"
branch_labels: str | Sequence[str] | None = None
# The backfill reads ``patients.status`` and ``patients.do_not_contact``
# (pat_0002); no new FK, so the depends_on guard can't see it.
depends_on: str | Sequence[str] | None = ("pat_0002",)

BACKFILL_SQL = """
UPDATE recalls AS r
SET status_before_archive = CASE
    WHEN r.linked_appointment_id IS NOT NULL THEN 'contacted_scheduled'
    WHEN r.contact_attempt_count > 0 THEN 'contacted_no_answer'
    ELSE 'pending'
END
FROM patients AS p
WHERE p.id = r.patient_id
  AND p.clinic_id = r.clinic_id
  AND p.status = 'archived'
  AND NOT p.do_not_contact
  AND r.status = 'needs_review'
"""


def upgrade() -> None:
    op.add_column(
        "recalls",
        sa.Column("status_before_archive", sa.String(length=30), nullable=True),
    )
    op.execute(BACKFILL_SQL)


def downgrade() -> None:
    op.drop_column("recalls", "status_before_archive")
