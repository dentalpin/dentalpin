"""Pydantic schemas for the patient_relationships module."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

RelationshipType = Literal["parent", "child", "spouse", "sibling", "guardian", "ward", "other"]

# Inverse label shown on the *related* patient's page. Symmetric types map
# to themselves; parent/child and guardian/ward are true inverses.
INVERSE_RELATIONSHIP_TYPE = {
    "parent": "child",
    "child": "parent",
    "guardian": "ward",
    "ward": "guardian",
    "spouse": "spouse",
    "sibling": "sibling",
    "other": "other",
}


class PatientRelationshipCreate(BaseModel):
    related_patient_id: UUID
    relationship_type: RelationshipType
    notes: str | None = None


class PatientRelationshipUpdate(BaseModel):
    notes: str | None = None


class PatientRelationshipResponse(BaseModel):
    id: UUID
    patient_id: UUID
    related_patient_id: UUID
    related_patient_name: str
    # From the perspective of the patient whose page this is rendered on —
    # already flipped to the inverse label when this row was found via the
    # related_patient_id side. See service.list_relationships_for_patient.
    relationship_type: str
    notes: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class FamilyRelationshipsRequest(BaseModel):
    """Bulk idempotent creation of sibling and parent-child family links."""

    child_ids: list[UUID] = Field(min_length=1, max_length=10)
    parent_patient_id: UUID | None = None
    link_siblings: bool = True
    excluded_sibling_ids: list[UUID] = Field(default_factory=list, max_length=10)
    notes: dict[UUID, str] = Field(default_factory=dict, max_length=10)


class FamilyRelationshipPairResult(BaseModel):
    patient_id: UUID
    related_patient_id: UUID
    relationship_type: RelationshipType


class FamilyRelationshipRejectedResult(BaseModel):
    patient_id: UUID
    related_patient_id: UUID
    relationship_type: RelationshipType
    reason: str


class FamilyRelationshipsResponse(BaseModel):
    created: list[FamilyRelationshipPairResult] = Field(default_factory=list)
    existing: list[FamilyRelationshipPairResult] = Field(default_factory=list)
    rejected: list[FamilyRelationshipRejectedResult] = Field(default_factory=list)
    created_count: int
    existing_count: int
    rejected_count: int
