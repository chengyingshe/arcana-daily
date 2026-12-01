from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models import CreditTransaction, User
from app.schemas.credits import CreditsOut, CreditTransactionOut

router = APIRouter(prefix="/api/v1", tags=["credits"])


@router.get("/credits", response_model=CreditsOut)
async def get_credits(user: Annotated[User, Depends(get_current_user)]):
    return CreditsOut(credits=user.credits, enabled=settings.CREDITS_ENABLED)


@router.get("/credits/transactions", response_model=list[CreditTransactionOut])
async def list_credit_transactions(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    result = await db.execute(
        select(CreditTransaction)
        .where(CreditTransaction.user_id == user.id)
        .order_by(CreditTransaction.created_at.desc())
        .limit(50)
    )
    return list(result.scalars().all())
