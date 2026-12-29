"""Pydantic schemas for the patients_clinical module."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.schemas import NotNull


def _blank_is_none(value: object) -> object:
    """A cleared input sends "" -- for a typed optional field that means "no value".

    Without this, clearing an e-mail, date or number input and saving answers
    422, so the form cannot be saved until the user types something back.
    """
    if isinstance(value, str) and not value.strip():
        return None
    return value


# --- Medical context -----------------------------------------------------


class MedicalContextBase(BaseModel):
    is_pregnant: bool = False
    pregnancy_week: int | None = Field(default=None, ge=1, le=42)
    is_lactating: bool = False

    is_on_anticoagulants: bool = False
    anticoagulant_medication: str | None = Field(default=None, max_length=100)
    inr_value: float | None = Field(default=None, ge=0, le=20)
    last_inr_date: date | None = None

    is_smoker: bool = False
    smoking_frequency: str | None = Field(default=None, max_length=100)
    alcohol_consumption: str | None = Field(default=None, max_length=100)

    bruxism: bool = False

    adverse_reactions_to_anesthesia: bool = False
    anesthesia_reaction_details: str | None = Field(default=None, max_length=500)

    _clear_blank = field_validator("pregnancy_week", "inr_value", "last_inr_date", mode="before")(
        _blank_is_none
    )


class MedicalContextUpdate(MedicalContextBase):
    pass


class MedicalContextResponse(MedicalContextBase):
    last_updated_at: datetime | None = None
    last_updated_by: UUID | None = None

    model_config = ConfigDict(from_attributes=True)


# --- Allergy ------------------------------------------------------------

# Only `high` and `critical` raise an alert (`compute_alerts`), so a value outside
# this set would be stored and silently raise none.
AllergySeverity = Literal["low", "medium", "high", "critical"]


class AllergyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    type: str | None = Field(default=None, max_length=50)
    severity: AllergySeverity = "medium"
    reaction: str | None = Field(default=None, max_length=500)
    notes: str | None = None
    # Loose link to an optional medical_reference list item (no DB FK —
    # stays null when that module isn't installed).
    reference_id: UUID | None = None


class AllergyUpdate(BaseModel):
    # NotNull[...] fields map to NOT NULL columns: an explicit null is a 422 (#1151).
    name: NotNull[str] = Field(default=None, min_length=1, max_length=100)
    type: str | None = Field(default=None, max_length=50)
    severity: NotNull[AllergySeverity] = None
    reaction: str | None = Field(default=None, max_length=500)
    notes: str | None = None
    reference_id: UUID | None = None


class AllergyResponse(AllergyCreate):
    id: UUID
    # Not the input Literal: rows stored before it was enforced must stay readable.
    severity: str
    status: str

    model_config = ConfigDict(from_attributes=True)


# --- Medication ---------------------------------------------------------


class MedicationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    dosage: str | None = Field(default=None, max_length=100)
    frequency: str | None = Field(default=None, max_length=100)
    start_date: date | None = None
    notes: str | None = None
    # Loose link to an optional medical_reference list item (no DB FK).
    reference_id: UUID | None = None


class MedicationUpdate(BaseModel):
    # NotNull[...] fields map to NOT NULL columns: an explicit null is a 422 (#1151).
    name: NotNull[str] = Field(default=None, min_length=1, max_length=100)
    dosage: str | None = Field(default=None, max_length=100)
    frequency: str | None = Field(default=None, max_length=100)
    start_date: date | None = None
    notes: str | None = None
    reference_id: UUID | None = None


class MedicationResponse(MedicationCreate):
    id: UUID
    status: str

    model_config = ConfigDict(from_attributes=True)


# --- Systemic disease ---------------------------------------------------


class SystemicDiseaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    type: str | None = Field(default=None, max_length=50)
    diagnosis_date: date | None = None
    is_controlled: bool = True
    is_critical: bool = False
    medications: str | None = None
    notes: str | None = None
    # Loose link to an optional medical_reference list item (no DB FK).
    reference_id: UUID | None = None


class SystemicDiseaseUpdate(BaseModel):
    # NotNull[...] fields map to NOT NULL columns: an explicit null is a 422 (#1151).
    name: NotNull[str] = Field(default=None, min_length=1, max_length=100)
    type: str | None = Field(default=None, max_length=50)
    diagnosis_date: date | None = None
    is_controlled: NotNull[bool] = None
    is_critical: NotNull[bool] = None
    medications: str | None = None
    notes: str | None = None
    reference_id: UUID | None = None


class SystemicDiseaseResponse(SystemicDiseaseCreate):
    id: UUID
    status: str

    model_config = ConfigDict(from_attributes=True)


# --- Surgical history ---------------------------------------------------


class SurgicalHistoryCreate(BaseModel):
    procedure: str = Field(min_length=1, max_length=200)
    surgery_date: date | None = None
    complications: str | None = None
    notes: str | None = None
    # Loose link to an optional medical_reference list item (no DB FK).
    reference_id: UUID | None = None

    _clear_blank = field_validator("surgery_date", mode="before")(_blank_is_none)


class SurgicalHistoryUpdate(BaseModel):
    # NotNull[...] fields map to NOT NULL columns: an explicit null is a 422 (#1151).
    procedure: NotNull[str] = Field(default=None, min_length=1, max_length=200)
    surgery_date: date | None = None
    complications: str | None = None
    notes: str | None = None
    reference_id: UUID | None = None


class SurgicalHistoryResponse(SurgicalHistoryCreate):
    id: UUID
    status: str

    model_config = ConfigDict(from_attributes=True)


# --- Emergency contact --------------------------------------------------


class EmergencyContactBase(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    relationship: str | None = Field(default=None, max_length=50)
    phone: str = Field(min_length=1, max_length=20)
    email: EmailStr | None = None
    is_legal_guardian: bool = False

    _clear_blank = field_validator("email", mode="before")(_blank_is_none)


class EmergencyContactUpsert(EmergencyContactBase):
    pass


class EmergencyContactResponse(EmergencyContactBase):
    status: str
    model_config = ConfigDict(from_attributes=True)


# --- Legal guardian -----------------------------------------------------


class LegalGuardianBase(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    relationship: str = Field(max_length=50)
    dni: str | None = Field(default=None, max_length=20)
    phone: str = Field(min_length=1, max_length=20)
    email: EmailStr | None = None
    address: str | None = Field(default=None, max_length=200)
    notes: str | None = None

    _clear_blank = field_validator("email", mode="before")(_blank_is_none)


class LegalGuardianUpsert(LegalGuardianBase):
    pass


class LegalGuardianResponse(LegalGuardianBase):
    status: str
    model_config = ConfigDict(from_attributes=True)


class GuardianCandidateSummary(BaseModel):
    source: Literal["patient", "guardian"]
    source_id: UUID
    name: str
    dni_masked: str | None = None
    phone: str | None = None


class GuardianCandidateDetail(BaseModel):
    source: Literal["patient", "guardian"]
    source_id: UUID
    name: str
    dni: str | None = None
    phone: str | None = None
    email: str | None = None
    address: str | None = None


class LegalGuardianBulkApplyRequest(LegalGuardianBase):
    """Apply the same legal guardian to up to 10 patients in one transaction."""

    patient_ids: list[UUID] = Field(min_length=1, max_length=10)


class LegalGuardianApplyItemResult(BaseModel):
    patient_id: UUID
    status: Literal["applied", "same", "has_other", "not_found"]
    existing_guardian_name: str | None = None


class LegalGuardianBulkApplyResponse(BaseModel):
    results: list[LegalGuardianApplyItemResult]
    applied_count: int
    same_count: int
    skipped_count: int
    not_found_count: int


class FamilyGuardianSummary(BaseModel):
    name: str
    relationship: str
    dni_masked: str | None = None
    phone: str
    email: str | None = None
    address: str | None = None
    matched_patient_id: UUID | None = None


class FamilyDerivedSibling(BaseModel):
    patient_id: UUID
    first_name: str
    last_name: str
    full_name: str
    date_of_birth: date | None = None
    phone: str | None = None
    guardian_name: str | None = None
    guardian_dni_masked: str | None = None
    guardian_relationship: str | None = None
    match_reason: Literal["same_guardian_dni"] = "same_guardian_dni"
    is_suggestion: bool = False


class FamilySuggestion(BaseModel):
    patient_id: UUID
    first_name: str
    last_name: str
    full_name: str
    date_of_birth: date | None = None
    phone: str | None = None
    guardian_name: str | None = None
    guardian_dni_masked: str | None = None
    guardian_phone: str | None = None
    guardian_relationship: str | None = None
    match_reasons: list[Literal["same_phone", "same_address"]]
    is_suggestion: bool = True


class PatientFamilyResponse(BaseModel):
    patient_id: UUID
    current_guardian: FamilyGuardianSummary | None = None
    derived_siblings: list[FamilyDerivedSibling] = Field(default_factory=list)
    suggestions: list[FamilySuggestion] = Field(default_factory=list)


# --- Aggregate medical history (legacy-shaped payload for the form) -----


class MedicalHistoryUpdate(BaseModel):
    """Bulk update payload mirroring the legacy JSONB shape.

    The frontend form submits the entire medical history in one go.
    Backend converts it into the normalized tables atomically.
    """

    allergies: list[AllergyCreate] = []
    medications: list[MedicationCreate] = []
    systemic_diseases: list[SystemicDiseaseCreate] = []
    surgical_history: list[SurgicalHistoryCreate] = []

    # As returned by GET. A save based on an outdated one is a 409.
    version: str | None = Field(default=None, max_length=64)

    is_pregnant: bool = False
    pregnancy_week: int | None = Field(default=None, ge=1, le=42)
    is_lactating: bool = False

    is_on_anticoagulants: bool = False
    anticoagulant_medication: str | None = Field(default=None, max_length=100)
    inr_value: float | None = Field(default=None, ge=0, le=20)
    last_inr_date: date | None = None

    is_smoker: bool = False
    smoking_frequency: str | None = Field(default=None, max_length=100)
    alcohol_consumption: str | None = Field(default=None, max_length=100)

    bruxism: bool = False

    adverse_reactions_to_anesthesia: bool = False
    anesthesia_reaction_details: str | None = Field(default=None, max_length=500)

    _clear_blank = field_validator("pregnancy_week", "inr_value", "last_inr_date", mode="before")(
        _blank_is_none
    )


class MedicalHistoryResponse(BaseModel):
    allergies: list[AllergyResponse] = []
    medications: list[MedicationResponse] = []
    systemic_diseases: list[SystemicDiseaseResponse] = []
    surgical_history: list[SurgicalHistoryResponse] = []

    # Opaque: send it back on PUT.
    version: str

    is_pregnant: bool = False
    pregnancy_week: int | None = None
    is_lactating: bool = False

    is_on_anticoagulants: bool = False
    anticoagulant_medication: str | None = None
    inr_value: float | None = None
    last_inr_date: date | None = None

    is_smoker: bool = False
    smoking_frequency: str | None = None
    alcohol_consumption: str | None = None

    bruxism: bool = False

    adverse_reactions_to_anesthesia: bool = False
    anesthesia_reaction_details: str | None = None

    last_updated_at: datetime | None = None
    last_updated_by: UUID | None = None


# --- Alerts (computed) --------------------------------------------------


class PatientAlert(BaseModel):
    type: str
    severity: str
    # Spanish fallback label; clients translate from ``type`` + ``params``.
    title: str
    details: str | None = None
    # Raw values behind the label, by ``type``: allergy/systemic_disease
    # ``name``, pregnancy ``week``, anticoagulant ``medication`` + ``inr``.
    params: dict[str, str | int | float | None] = Field(default_factory=dict)


class PatientAlertsResponse(BaseModel):
    alerts: list[PatientAlert]
