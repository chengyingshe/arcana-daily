from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel


class CreditsOut(BaseModel):
    credits: int
    enabled: bool = True


class CreditTransactionOut(BaseModel):
    id: uuid.UUID
    amount: int
    balance_after: int
    kind: str
    created_at: datetime | None = None

    model_config = {"from_attributes": True}
