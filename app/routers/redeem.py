from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models import User
from app.schemas.redeem import RedeemRequest, RedeemResult
from app.services.redeem_service import RedeemError, redeem_code

router = APIRouter(prefix="/codes", tags=["redeem-codes"])


@router.post("/redeem", response_model=RedeemResult)
async def redeem(
    body: RedeemRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if not settings.CREDITS_ENABLED:
        return RedeemResult(
            credits=0,
            new_balance=user.credits,
            enabled=False,
            message="积分系统已关闭，注册用户可免费使用",
        )
    try:
        credits, new_balance = await redeem_code(db, user_id=user.id, raw_code=body.code)
    except RedeemError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return RedeemResult(credits=credits, new_balance=new_balance)
