"""Schemas for treasury."""

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.schemas import NotNull


class AccountCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    kind: Literal["cash", "bank"] = "cash"
    opening_balance: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)


class AccountUpdate(BaseModel):
    """All-optional: PATCH semantics with exclude_unset (M4).

    Both map to NOT NULL columns: an explicit null is a 422 (#1365).
    """

    name: NotNull[str] = Field(default=None, min_length=1, max_length=60)
    is_active: NotNull[bool] = None


class AccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    kind: str
    opening_balance: Decimal
    is_active: bool
    balance: Decimal = Decimal("0")


class TransferRequest(BaseModel):
    from_account_id: UUID
    to_account_id: UUID
    amount: Decimal = Field(gt=0, le=Decimal("9999999999.99"), max_digits=12, decimal_places=2)
    memo: str | None = Field(default=None, max_length=500)
    at: datetime | None = None


class CorrectionRequest(BaseModel):
    amount: Decimal = Field(gt=0, le=Decimal("9999999999.99"), max_digits=12, decimal_places=2)
    direction: Literal["in", "out"]
    memo: str = Field(min_length=1, max_length=500)
    at: datetime | None = None


class EntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account_id: UUID
    group_id: UUID
    kind: str
    amount: Decimal
    at: datetime
    memo: str | None
    created_by: UUID | None = None
