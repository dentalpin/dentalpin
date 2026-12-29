"""Pydantic schemas for the patients module.

After Fase B.4 this module only owns patient identity + demographics +
billing. Medical history, emergency contact, legal guardian and alert
shapes live in ``app.modules.patients_clinical.schemas``.
"""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.core.schemas import NotNull

# --- Billing -------------------------------------------------------------


class BillingAddress(BaseModel):
    street: str | None = None
    city: str | None = None
    postal_code: str | None = None
    province: str | None = None
    country: str = "ES"


# --- Patient CRUD --------------------------------------------------------


MAX_PATIENT_LIST_IDS = 10_000


class PatientListRequest(BaseModel):
    patient_ids: list[UUID] = Field(max_length=MAX_PATIENT_LIST_IDS)


class SecondaryPhone(BaseModel):
    number: str = Field(min_length=1, max_length=20)
    label: str = Field(min_length=1, max_length=50)


class PatientCreate(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    secondary_phones: list[SecondaryPhone] | None = None
    email: EmailStr | None = None
    date_of_birth: date | None = None
    notes: str | None = None
    do_not_contact: bool = False
    national_id: str | None = Field(default=None, max_length=50)
    national_id_type: str | None = Field(default=None, max_length=20)
    billing_name: str | None = Field(default=None, max_length=200)
    billing_tax_id: str | None = Field(default=None, max_length=50)
    billing_address: BillingAddress | None = None
    billing_email: EmailStr | None = None


class PatientUpdate(BaseModel):
    # NotNull[...] fields map to NOT NULL columns: an explicit null is a 422 (#1151).
    first_name: NotNull[str] = Field(default=None, min_length=1, max_length=100)
    last_name: NotNull[str] = Field(default=None, min_length=1, max_length=100)
    phone: str | None = Field(default=None, max_length=20)
    secondary_phones: list[SecondaryPhone] | None = None
    email: EmailStr | None = None
    date_of_birth: date | None = None
    notes: str | None = None
    status: Literal["active", "archived"] | None = None
    do_not_contact: NotNull[bool] = None
    billing_name: str | None = Field(default=None, max_length=200)
    billing_tax_id: str | None = Field(default=None, max_length=50)
    billing_address: BillingAddress | None = None
    billing_email: EmailStr | None = None


class PatientResponse(BaseModel):
    id: UUID
    clinic_id: UUID
    first_name: str
    last_name: str
    phone: str | None
    secondary_phones: list[SecondaryPhone] | None = None
    email: str | None
    date_of_birth: date | None
    notes: str | None
    status: str
    do_not_contact: bool
    billing_name: str | None
    billing_tax_id: str | None
    billing_address: dict | None
    billing_email: str | None
    has_complete_billing_info: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PatientRecentResponse(PatientResponse):
    """A recent patient plus the visit date the ranking used.

    ``last_visit`` is the latest completed appointment or performed
    treatment; ``None`` when the clinic has no visits yet.
    """

    last_visit: datetime | None = None


class PatientBrief(BaseModel):
    """Brief patient info for lists and references across modules."""

    id: UUID
    first_name: str
    last_name: str
    phone: str | None
    email: str | None

    model_config = ConfigDict(from_attributes=True)


# --- Extended demographics ----------------------------------------------


class PatientAddress(BaseModel):
    street: str | None = None
    city: str | None = None
    postal_code: str | None = None
    province: str | None = None
    country: str = "ES"


class PatientExtendedResponse(PatientResponse):
    gender: str | None = None
    national_id: str | None = None
    national_id_type: str | None = None
    profession: str | None = None
    workplace: str | None = None
    preferred_language: str = "es"
    address: PatientAddress | None = None
    photo_url: str | None = None


class PatientExtendedUpdate(PatientUpdate):
    gender: str | None = Field(default=None, max_length=20)
    national_id: str | None = Field(default=None, max_length=50)
    national_id_type: str | None = Field(default=None, max_length=20)
    profession: str | None = Field(default=None, max_length=100)
    workplace: str | None = Field(default=None, max_length=200)
    preferred_language: str | None = Field(default=None, max_length=10)
    address: PatientAddress | None = None
    photo_url: str | None = Field(default=None, max_length=500)


class CsvRowError(BaseModel):
    row: int
    message: str


class CsvRowDuplicate(BaseModel):
    row: int
    patient_id: UUID | None
    matched_on: str


class PatientImportReport(BaseModel):
    """Dry-run validation or commit result for a patients CSV upload."""

    total: int
    valid: int
    created: int
    skipped: int = 0
    errors: list[CsvRowError]
    duplicates: list[CsvRowDuplicate] = []
