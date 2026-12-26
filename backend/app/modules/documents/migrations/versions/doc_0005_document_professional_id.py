"""Add ``professional_id`` to ``generated_documents`` for informed consents.

Nullable: legacy documents and non-consent document types do not require a
practitioner column. New informed consents record the chosen practitioner here
while keeping ``created_by`` for the staff member who prepared the document.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "doc_0005"
down_revision = "doc_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "generated_documents",
        sa.Column(
            "professional_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_generated_documents_professional_id",
        "generated_documents",
        ["professional_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_generated_documents_professional_id", table_name="generated_documents")
    op.drop_column("generated_documents", "professional_id")
