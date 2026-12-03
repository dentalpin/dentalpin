"""Pydantic schemas for lab_orders."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.schemas import NotNull

WorkType = Literal[
    "crown", "bridge", "denture", "implant", "veneer", "orthodontic", "repair", "other"
]
OrderStatus = Literal["sent", "in_progress", "ready", "received", "cancelled"]
ImpressionType = Literal["alginate", "pvs_silicone", "digital_scan", "other"]
ShadeSelection = Literal[
    "A1",
    "A2",
    "A3",
    "A3.5",
    "A4",
    "B1",
    "B2",
    "B3",
    "B4",
    "C1",
    "C2",
    "C3",
    "C4",
    "D2",
    "D3",
    "D4",
]


class LabOrderCreate(BaseModel):
    patient_id: UUID
    lab_contact_id: UUID
    work_type: WorkType
    tooth_reference: str | None = Field(default=None, max_length=50)
    impression_type: ImpressionType | None = None
    antagonist_info: str | None = Field(default=None, max_length=500)
    shade: ShadeSelection | None = None
    sent_date: date
    expected_date: date | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _expected_not_before_sent(self) -> "LabOrderCreate":
        # #1398 — the update path checks the same rule against the stored
        # sent_date in LabOrderService.update_order.
        if self.expected_date is not None and self.expected_date < self.sent_date:
            raise ValueError("expected_date cannot be earlier than sent_date")
        return self


class LabOrderUpdate(BaseModel):
    lab_contact_id: NotNull[UUID] = None
    work_type: NotNull[WorkType] = None
    tooth_reference: str | None = Field(default=None, max_length=50)
    impression_type: ImpressionType | None = None
    antagonist_info: str | None = Field(default=None, max_length=500)
    shade: ShadeSelection | None = None
    status: NotNull[OrderStatus] = None
    expected_date: date | None = None
    received_date: date | None = None
    notes: str | None = Field(default=None, max_length=2000)


class LabOrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    clinic_id: UUID
    patient_id: UUID
    patient_name: str
    lab_contact_id: UUID
    lab_contact_name: str
    work_type: WorkType
    tooth_reference: str | None
    impression_type: ImpressionType | None
    antagonist_info: str | None
    shade: ShadeSelection | None
    status: OrderStatus
    sent_date: date
    expected_date: date | None
    received_date: date | None
    notes: str | None
    created_by: UUID | None
    created_at: datetime
    updated_at: datetime
