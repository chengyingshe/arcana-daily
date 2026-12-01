from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class AdminStatsOut(BaseModel):
    users_total: int
    credits_granted: int
    redemptions_total: int
    today_generations: int = 0
    mcp_calls: int = 0
    credits_spent: int = 0


class AdminUserOut(BaseModel):
    id: uuid.UUID
    email: str
    name: str
    credits: int
    role: str
    is_active: bool
    created_at: datetime | None
    github_linked: bool
    google_linked: bool


class AdminUsersOut(BaseModel):
    items: list[AdminUserOut]
    total: int


class AdjustCreditsRequest(BaseModel):
    amount: int = Field(..., ge=-1000000, le=1000000)


class SetActiveRequest(BaseModel):
    is_active: bool
