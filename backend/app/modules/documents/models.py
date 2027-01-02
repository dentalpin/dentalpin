"""SQLAlchemy models for the documents module."""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class DocumentType(enum.StrEnum):
    """Supported document types."""

    PRESCRIPTION = "prescription"
    MEDICAL_CERTIFICATE = "medical_certificate"
    REFERRAL = "referral"
    RADIOLOGY_REQUEST = "radiology_request"
    INFORMED_CONSENT = "informed_consent"


class DocumentStatus(enum.StrEnum):
    """Document lifecycle status."""

    DRAFT = "draft"
    GENERATED = "generated"
    ARCHIVED = "archived"
    DELETED = "deleted"  # Internal only, never accepted by DocumentUpdate.


class GeneratedDocument(Base):
    """A generated document (prescription, certificate, referral, radiology request)."""

    __tablename__ = "generated_documents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("clinics.id"),
        nullable=False,
        index=True,
    )
    patient_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("patients.id"),
        nullable=False,
        index=True,
    )
    document_type: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), server_default="draft")
    content: Mapped[dict] = mapped_column(JSONB, default=dict)
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
    )
    professional_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
        index=True,
    )
    # Template the consent was created from, and a copy of its purpose at that
    # time: editing a template never changes what was already issued or signed.
    template_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("consent_templates.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    purpose: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    __table_args__ = (
        Index(
            "ix_generated_documents_clinic_type",
            "clinic_id",
            "document_type",
        ),
    )


CONSENT_TEMPLATE_PURPOSES = (
    "treatment",
    "data_protection",
    "whatsapp",
    "commercial",
    "review_reminders",
)


class ConsentTemplate(Base):
    """Clinic-owned text; issued consents retain their own snapshot."""

    __tablename__ = "consent_templates"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clinics.id"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    # Archived templates are hidden from the consent picker but stay readable;
    # consents created from them keep their own text snapshot.
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    # What the template is for; ``treatment`` is the default and changes nothing.
    purpose: Mapped[str] = mapped_column(
        String(20), nullable=False, default="treatment", server_default="treatment"
    )
    # Position in the template lists, set by moving templates up and down in Settings.
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "purpose IN ('treatment', 'data_protection', 'whatsapp', 'commercial', "
            "'review_reminders')",
            name="ck_consent_templates_purpose",
        ),
    )


class ConsentTemplateTreatment(Base):
    """Catalog treatments that call for a consent template (many to many)."""

    __tablename__ = "consent_template_treatments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clinics.id"), nullable=False
    )
    template_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("consent_templates.id", ondelete="CASCADE"),
        nullable=False,
    )
    catalog_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("treatment_catalog_items.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("template_id", "catalog_item_id", name="uq_consent_template_treatment"),
        Index("ix_consent_template_treatments_clinic_item", "clinic_id", "catalog_item_id"),
    )


class ConsentSigningLink(Base):
    """A hashed bearer credential for exactly one consent operation."""

    __tablename__ = "consent_signing_links"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clinics.id"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("generated_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    purpose: Mapped[str] = mapped_column(String(12), nullable=False)
    locale: Mapped[str] = mapped_column(String(10), nullable=False, server_default="es")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ConsentEvidence(Base):
    """Immutable evidence for either the original signature or revocation."""

    __tablename__ = "consent_evidence"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    clinic_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("clinics.id"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("generated_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    purpose: Mapped[str] = mapped_column(String(12), nullable=False)
    signer_name: Mapped[str] = mapped_column(String(200), nullable=False)
    relationship_to_patient: Mapped[str] = mapped_column(String(30), nullable=False)
    # Identity document number of the signer (DNI/NIE/passport). Required for
    # guardians and representatives; NULL on rows signed before #1171.
    signer_id_document: Mapped[str | None] = mapped_column(String(32))
    signed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)

    __table_args__ = (
        Index("uq_consent_evidence_document_purpose", "document_id", "purpose", unique=True),
    )
