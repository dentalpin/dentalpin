"""Pydantic schemas for the documents module."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

_DATE_FIELDS = ("valid_from", "valid_until", "date")
_HHMM_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")

# ---------------------------------------------------------------------------
# Create / Update schemas
# ---------------------------------------------------------------------------


class MedicationItem(BaseModel):
    """A single medication line in a prescription."""

    name: str
    dose: str = ""
    frequency: str = ""
    duration: str = ""
    notes: str = ""


class PrescriptionContent(BaseModel):
    """Content payload for a prescription document."""

    diagnosis: str = ""
    medications: list[MedicationItem] = Field(default_factory=list)
    notes: str = ""


class MedicalCertificateContent(BaseModel):
    """Content payload for a medical certificate."""

    diagnosis: str = ""
    description: str = ""
    recommendations: str = ""
    valid_from: date | None = None
    valid_until: date | None = None

    @field_validator("valid_from", "valid_until", mode="before")
    @classmethod
    def _empty_date_is_none(cls, value: object) -> object:
        if value == "":
            return None
        return value


class ReferralContent(BaseModel):
    """Content payload for a referral letter."""

    referred_to: str = ""
    specialty: str = ""
    reason: str = ""
    clinical_summary: str = ""
    notes: str = ""


class RadiologyRequestContent(BaseModel):
    """Content payload for a radiology request."""

    exam_type: str = ""
    region: str = ""
    clinical_question: str = ""
    notes: str = ""


class TreatmentReportContent(BaseModel):
    """Content payload for a patient treatment-need report."""

    addressee: str = Field(default="", max_length=200)
    treatment: str = Field(default="", max_length=500)
    tooth: str = Field(default="", max_length=50)
    reason: str = Field(default="", max_length=1000)
    in_orthodontics: bool = False
    extra: str = Field(default="", max_length=2000)
    # Free-text body written/edited by the user. When non-empty the PDF prints it
    # instead of the generated sentences, extra and closing line.
    body: str = Field(default="", max_length=8000)
    doctor_name: str = Field(default="", max_length=200)
    doctor_license: str = Field(default="", max_length=50)
    doctor_id: str | None = Field(default=None, max_length=64)
    reviewed: bool = False


class TreatmentSummaryItem(BaseModel):
    """A single performed treatment line in a treatment summary."""

    date: str = Field(default="", max_length=30)
    treatment: str = Field(default="", max_length=500)
    tooth: str = Field(default="", max_length=50)


class TreatmentSummaryContent(BaseModel):
    """Content payload for a performed-treatments summary report."""

    addressee: str = Field(default="", max_length=200)
    items: list[TreatmentSummaryItem] = Field(default_factory=list, max_length=200)
    extra: str = Field(default="", max_length=2000)
    # Free-text body written/edited by the user. When non-empty the PDF prints it
    # instead of the generated sentences, extra and closing line.
    body: str = Field(default="", max_length=8000)
    doctor_name: str = Field(default="", max_length=200)
    doctor_license: str = Field(default="", max_length=50)
    doctor_id: str | None = Field(default=None, max_length=64)
    reviewed: bool = False


class AttendanceCertificateContent(BaseModel):
    """Content payload for a clinic attendance certificate.

    Forbids extra keys so clinical data (diagnosis, treatment, appointment
    type, notes) can never be stored or printed on a reception certificate.
    """

    model_config = ConfigDict(extra="forbid")

    addressee: str = Field(default="", max_length=200)
    date: date
    time_from: str | None = Field(default=None, max_length=5)
    time_to: str | None = Field(default=None, max_length=5)
    attended_by: Literal["patient", "companion"] = "patient"
    companion_name: str | None = Field(default=None, max_length=200)
    companion_relationship: str | None = Field(default=None, max_length=100)
    body: str = Field(default="", max_length=8000)

    @field_validator("time_from", "time_to", mode="before")
    @classmethod
    def _validate_time(cls, value: object) -> str | None:
        if value is None or value == "":
            return None
        if not isinstance(value, str):
            raise ValueError("Time must be formatted as HH:MM")
        stripped = value.strip()
        if not stripped:
            return None
        if not _HHMM_RE.match(stripped):
            raise ValueError("Time must be formatted as HH:MM (00:00–23:59)")
        return stripped

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> AttendanceCertificateContent:
        if (self.time_from is None) != (self.time_to is None):
            raise ValueError("Both time_from and time_to must be provided together")
        if self.time_from is not None and self.time_to is not None:
            if self.time_to < self.time_from:
                raise ValueError("time_to must be greater than or equal to time_from")
        if self.attended_by == "companion":
            name = (self.companion_name or "").strip()
            rel = (self.companion_relationship or "").strip()
            if not name:
                raise ValueError("companion_name is required when attended_by is 'companion'")
            if not rel:
                raise ValueError(
                    "companion_relationship is required when attended_by is 'companion'"
                )
            self.companion_name = name
            self.companion_relationship = rel
        else:
            self.companion_name = None
            self.companion_relationship = None
        return self


CONTENT_SCHEMAS: dict[str, type[BaseModel]] = {
    "prescription": PrescriptionContent,
    "medical_certificate": MedicalCertificateContent,
    "referral": ReferralContent,
    "radiology_request": RadiologyRequestContent,
    "treatment_report": TreatmentReportContent,
    "treatment_summary": TreatmentSummaryContent,
    "attendance_certificate": AttendanceCertificateContent,
}


def normalize_content(document_type: str, value: object) -> object:
    """Validate ``content`` against the schema of ``document_type``.

    The typed content schemas are the single source of truth for each
    document type's shape. Validating normalizes (date coercion,
    defaults, unknown keys dropped) and raises ``ValidationError`` for a
    payload that does not fit. Types without a schema (consents) and
    non-dict values are returned unchanged. Shared by ``DocumentCreate``
    (``POST /documents``, the copilot tool) and
    ``DocumentService.update_document`` (``PATCH /documents/{id}``).
    """
    if not isinstance(value, dict):
        return value
    schema = CONTENT_SCHEMAS.get(str(document_type))
    if schema is None:
        return value
    parsed = schema.model_validate(value)
    dumped = parsed.model_dump(exclude_none=True)
    # ``date`` objects are not JSON-serializable for the JSONB
    # column — normalize to ISO strings.
    return {
        k: v.isoformat() if k in _DATE_FIELDS and isinstance(v, date) else v
        for k, v in dumped.items()
    }


def validation_detail(exc: ValidationError, prefix: str = "") -> str:
    """Compact, human/LLM-readable summary of a pydantic ValidationError."""
    parts = []
    for err in exc.errors(include_url=False):
        loc = [prefix] if prefix else []
        loc += [str(part) for part in err["loc"]]
        parts.append(f"{'.'.join(loc)}: {err['msg']}")
    return "; ".join(parts)


class DocumentCreate(BaseModel):
    """Schema for creating a new document."""

    patient_id: UUID
    document_type: Literal[
        "prescription",
        "medical_certificate",
        "referral",
        "radiology_request",
        "treatment_report",
        "treatment_summary",
        "attendance_certificate",
    ]
    title: str = Field(..., max_length=200)
    content: dict = Field(default_factory=dict)

    @field_validator("content")
    @classmethod
    def _validate_content(cls, value: object, info) -> dict:
        """Validate ``content`` against the type-specific schema.

        The typed content schemas are the single source of truth for
        each document type's shape. Validating here normalizes
        (date coercion, defaults) and rejects payloads that don't fit
        the declared document_type with a 422.
        """
        return normalize_content(str(info.data.get("document_type", "")), value)


class DocumentUpdate(BaseModel):
    """Schema for updating an existing document (partial)."""

    title: str | None = Field(default=None, max_length=200)
    content: dict | None = None
    status: Literal["draft", "generated", "archived"] | None = None


# ---------------------------------------------------------------------------
# Letterhead settings
# ---------------------------------------------------------------------------


class LetterheadSettings(BaseModel):
    """Per-clinic letterhead overrides for generated PDFs.

    Persisted under ``clinic.settings["documents"]["letterhead"]``.
    Every field is optional — an unset field falls back to the
    clinic's native profile (name, address, phone, email, tax_id).
    ``logo`` holds an inline data-URL or empty string.
    """

    name: str | None = None
    address: str | None = None
    phone: str | None = None
    email: str | None = None
    registration_number: str | None = None
    logo: str | None = None


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class DocumentResponse(BaseModel):
    """Schema returned to the client."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    clinic_id: UUID
    patient_id: UUID
    document_type: str
    title: str
    status: str
    content: dict
    file_path: str | None = None
    created_by: UUID | None = None
    created_at: datetime
    updated_at: datetime


class DocumentGenerateRequest(BaseModel):
    """Request to generate (render) a document as PDF."""

    document_id: UUID
