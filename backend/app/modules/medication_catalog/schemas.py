"""Pydantic schemas for the medication catalog."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.schemas import NotNull

from .models import MEDICATION_FORMS

MedicationForm = Literal[
    "tablet",
    "capsule",
    "syrup",
    "suspension",
    "injection",
    "topical",
    "drops",
    "spray",
    "mouthwash",
    "gel",
    "cream",
    "paste",
    "varnish",
    "other",
]

assert set(MEDICATION_FORMS) == set(MedicationForm.__args__)  # keep in sync


def _strip_name(value: str | None) -> str | None:
    """Store the name trimmed of all edge whitespace (tab, newline, NBSP).

    The unique index key is ``lower(btrim(name))`` and Postgres ``btrim``
    trims only plain spaces, while the service lookup uses Python
    ``strip()``. Storing the stripped value makes both agree (#1397).
    """
    if value is None:
        return None
    value = value.strip()
    if not value:
        raise ValueError("name must not be blank")
    return value


class MedicationCatalogCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    dose: str | None = Field(default=None, max_length=50)
    unit: str | None = Field(default=None, max_length=20)
    form: MedicationForm = "tablet"
    requires_prescription: bool = True
    is_active: bool = True

    _strip = field_validator("name")(_strip_name)


class MedicationCatalogUpdate(BaseModel):
    name: NotNull[str] = Field(default=None, min_length=1, max_length=150)
    dose: str | None = Field(default=None, max_length=50)
    unit: str | None = Field(default=None, max_length=20)
    form: NotNull[MedicationForm] = None
    requires_prescription: NotNull[bool] = None
    is_active: NotNull[bool] = None

    _strip = field_validator("name")(_strip_name)


class MedicationCatalogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    clinic_id: UUID
    name: str
    dose: str | None
    unit: str | None
    form: str
    requires_prescription: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime


class MedicationSeedSummary(BaseModel):
    created: int
    skipped: int
