"""Consent template purpose, template links to treatments and document template/purpose.

* ``consent_templates.purpose``: what a template is for. Only ``treatment``
  changes nothing today; the other four are read by the patient-file widget.
* ``consent_template_treatments``: which catalog treatments need a template.
* ``generated_documents.template_id`` / ``purpose``: filled when a consent is
  created, so the inbox does not parse ``content`` JSON and editing a template
  never changes what was already signed.
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "doc_0006"
down_revision = "doc_0005"
branch_labels = None
# ``treatment_catalog_items`` is created by the first catalog revision.
depends_on = ("cat_0001",)

PURPOSES = ("treatment", "data_protection", "whatsapp", "commercial", "review_reminders")


def upgrade() -> None:
    op.add_column(
        "consent_templates",
        sa.Column("purpose", sa.String(20), nullable=False, server_default="treatment"),
    )
    # Order chosen in Settings; existing templates keep today's alphabetical order.
    op.add_column(
        "consent_templates",
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )
    op.execute(
        """
        UPDATE consent_templates t
        SET sort_order = r.n * 10
        FROM (
            SELECT id, row_number() OVER (PARTITION BY clinic_id ORDER BY title, id) AS n
            FROM consent_templates
        ) r
        WHERE r.id = t.id
        """
    )
    values = ", ".join(f"'{value}'" for value in PURPOSES)
    op.create_check_constraint(
        "ck_consent_templates_purpose", "consent_templates", f"purpose IN ({values})"
    )

    op.add_column(
        "generated_documents",
        sa.Column(
            "template_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("consent_templates.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("generated_documents", sa.Column("purpose", sa.String(20), nullable=True))
    op.create_index("ix_generated_documents_template_id", "generated_documents", ["template_id"])
    # Existing consents: link them to their template when ``content.template_id``
    # is a template of the same clinic; the rest stay NULL.
    op.execute(
        """
        UPDATE generated_documents d
        SET template_id = t.id, purpose = t.purpose
        FROM consent_templates t
        WHERE d.document_type = 'informed_consent'
          AND d.content ->> 'template_id' ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
          AND t.id = (d.content ->> 'template_id')::uuid
          AND t.clinic_id = d.clinic_id
        """
    )

    op.create_table(
        "consent_template_treatments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "clinic_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("clinics.id"),
            nullable=False,
        ),
        sa.Column(
            "template_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("consent_templates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "catalog_item_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("treatment_catalog_items.id"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("template_id", "catalog_item_id", name="uq_consent_template_treatment"),
    )
    op.create_index(
        "ix_consent_template_treatments_clinic_item",
        "consent_template_treatments",
        ["clinic_id", "catalog_item_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_consent_template_treatments_clinic_item", table_name="consent_template_treatments"
    )
    op.drop_table("consent_template_treatments")
    op.drop_index("ix_generated_documents_template_id", table_name="generated_documents")
    op.drop_column("generated_documents", "purpose")
    op.drop_column("generated_documents", "template_id")
    op.drop_constraint("ck_consent_templates_purpose", "consent_templates", type_="check")
    op.drop_column("consent_templates", "purpose")
    op.drop_column("consent_templates", "sort_order")
