from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class RedeemRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=64)

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        return value.strip().upper()


class RedeemResult(BaseModel):
    credits: int
    new_balance: int
    enabled: bool = True
    message: str | None = None


class CreateRedeemCodesRequest(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=64)
    credits: int = Field(..., gt=0, le=1000000)
    max_uses: int = Field(default=1, gt=0, le=1000000)
    expires_at: datetime | None = None
    quantity: int = Field(default=1, gt=0, le=100)


class RedeemRecordOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    user_email: str
    credits: int
    redeemed_at: datetime | None


class RedeemCodeOut(BaseModel):
    id: uuid.UUID
    code: str
    credits: int
    max_uses: int
    used_count: int
    expires_at: datetime | None
    is_active: bool
    created_by: uuid.UUID
    creator_name: str
    created_at: datetime | None
    records: list[RedeemRecordOut] = []


class UpdateRedeemCodeRequest(BaseModel):
    credits: int = Field(..., gt=0, le=1000000)
    max_uses: int = Field(..., gt=0, le=1000000)


class SetCodeActiveRequest(BaseModel):
    is_active: bool
