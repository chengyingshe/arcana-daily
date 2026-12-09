from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.dependencies import get_current_admin
from app.models import CreditTransaction, DailyDraw, DayCard, OAuthAccount, Reading, RedeemCode, RedeemRecord, User
from app.schemas.admin import (
    AdjustCreditsRequest, AdminStatsOut, AdminUserOut, AdminUsersOut, SetActiveRequest,
)
from app.schemas.redeem import (
    CreateRedeemCodesRequest, RedeemCodeOut, RedeemRecordOut, SetCodeActiveRequest, UpdateRedeemCodeRequest,
)
from app.services.redeem_service import generate_code, normalize_code

router = APIRouter(prefix="/admin", tags=["admin"])


def user_out(user: User) -> AdminUserOut:
    providers = {account.provider for account in user.oauth_accounts}
    return AdminUserOut(
        id=user.id, email=user.email, name=user.name, credits=user.credits,
        role=user.role, is_active=user.is_active, created_at=user.created_at,
        github_linked="github" in providers, google_linked="google" in providers,
    )


def code_out(code: RedeemCode) -> RedeemCodeOut:
    return RedeemCodeOut(
        id=code.id, code=code.code, credits=code.credits, max_uses=code.max_uses,
        used_count=code.used_count, expires_at=code.expires_at, is_active=code.is_active,
        created_by=code.created_by, creator_name=code.creator.name, created_at=code.created_at,
        records=[RedeemRecordOut(
            id=r.id, user_id=r.user_id, user_email=r.user.email,
            credits=r.credits, redeemed_at=r.redeemed_at,
        ) for r in code.records],
    )


@router.get("/stats", response_model=AdminStatsOut)
async def stats(admin: Annotated[User, Depends(get_current_admin)], db: Annotated[AsyncSession, Depends(get_db)]):
    users = (await db.execute(select(func.count(User.id)))).scalar_one()
    granted = (await db.execute(select(func.coalesce(func.sum(CreditTransaction.amount), 0)).where(CreditTransaction.amount > 0))).scalar_one()
    redemptions = (await db.execute(select(func.count(RedeemRecord.id)))).scalar_one()
    today_generations = 0
    mcp_calls = 0
    for cls in (DailyDraw, Reading, DayCard):
        today_generations += (await db.execute(select(func.count(cls.id)).where(func.date(cls.created_at) == func.current_date()))).scalar_one()
        mcp_calls += (await db.execute(select(func.count(cls.id)).where(cls.source == "mcp"))).scalar_one()
    credits_spent = -(await db.execute(select(func.coalesce(func.sum(CreditTransaction.amount), 0)).where(CreditTransaction.amount < 0))).scalar_one()
    return AdminStatsOut(users_total=users, credits_granted=granted, redemptions_total=redemptions, today_generations=today_generations, mcp_calls=mcp_calls, credits_spent=credits_spent)


@router.get("/users", response_model=AdminUsersOut)
async def users(
    admin: Annotated[User, Depends(get_current_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    search: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
):
    where = User.email.ilike(f"%{search}%") if search else None
    count_stmt = select(func.count(User.id))
    stmt = select(User).options(selectinload(User.oauth_accounts)).order_by(User.created_at.desc())
    if where is not None:
        count_stmt, stmt = count_stmt.where(where), stmt.where(where)
    total = (await db.execute(count_stmt)).scalar_one()
    result = await db.execute(stmt.offset((page - 1) * page_size).limit(page_size))
    return AdminUsersOut(items=[user_out(u) for u in result.scalars().all()], total=total)


@router.post("/users/{user_id}/credits", response_model=AdminUserOut)
async def adjust_credits(
    user_id: uuid.UUID, body: AdjustCreditsRequest,
    admin: Annotated[User, Depends(get_current_admin)], db: Annotated[AsyncSession, Depends(get_db)],
):
    if body.amount == 0:
        raise HTTPException(status_code=400, detail="积分调整不能为 0")
    user = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.credits + body.amount < 0:
        raise HTTPException(status_code=400, detail="积分余额不能为负数")
    user.credits += body.amount
    db.add(CreditTransaction(user_id=user.id, amount=body.amount, balance_after=user.credits, kind="admin_adjust"))
    await db.flush()
    return user_out(user)


@router.put("/users/{user_id}/active", response_model=AdminUserOut)
async def set_active(
    user_id: uuid.UUID, body: SetActiveRequest,
    admin: Annotated[User, Depends(get_current_admin)], db: Annotated[AsyncSession, Depends(get_db)],
):
    if user_id == admin.id and not body.is_active:
        raise HTTPException(status_code=400, detail="管理员不能停用自己")
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    user.is_active = body.is_active
    await db.flush()
    return user_out(user)


@router.post("/codes", response_model=list[RedeemCodeOut])
async def create_codes(
    body: CreateRedeemCodesRequest,
    admin: Annotated[User, Depends(get_current_admin)], db: Annotated[AsyncSession, Depends(get_db)],
):
    if body.code and body.quantity != 1:
        raise HTTPException(status_code=400, detail="指定兑换码时只能生成一个")
    if body.expires_at is not None and body.expires_at.tzinfo is None:
        raise HTTPException(status_code=400, detail="有效期必须包含时区")
    created = []
    for _ in range(body.quantity):
        value = normalize_code(body.code) if body.code else generate_code()
        while (await db.execute(select(RedeemCode.id).where(RedeemCode.code == value))).scalar_one_or_none() is not None:
            if body.code:
                raise HTTPException(status_code=409, detail="兑换码已存在")
            value = generate_code()
        code = RedeemCode(code=value, credits=body.credits, max_uses=body.max_uses,
                          expires_at=body.expires_at, created_by=admin.id)
        db.add(code)
        created.append(code)
    await db.flush()
    result = await db.execute(
        select(RedeemCode)
        .where(RedeemCode.id.in_([code.id for code in created]))
        .options(
            selectinload(RedeemCode.creator),
            selectinload(RedeemCode.records).selectinload(RedeemRecord.user),
        )
    )
    return [code_out(code) for code in result.scalars().all()]


@router.get("/codes", response_model=list[RedeemCodeOut])
async def list_codes(admin: Annotated[User, Depends(get_current_admin)], db: Annotated[AsyncSession, Depends(get_db)]):
    result = await db.execute(select(RedeemCode).options(
        selectinload(RedeemCode.creator), selectinload(RedeemCode.records).selectinload(RedeemRecord.user)
    ).order_by(RedeemCode.created_at.desc()))
    return [code_out(c) for c in result.scalars().all()]


@router.put("/codes/{code_id}/active", response_model=RedeemCodeOut)
async def set_code_active(
    code_id: uuid.UUID, body: SetCodeActiveRequest,
    admin: Annotated[User, Depends(get_current_admin)], db: Annotated[AsyncSession, Depends(get_db)],
):
    result = await db.execute(select(RedeemCode).where(RedeemCode.id == code_id).options(
        selectinload(RedeemCode.creator), selectinload(RedeemCode.records).selectinload(RedeemRecord.user)))
    code = result.scalar_one_or_none()
    if code is None:
        raise HTTPException(status_code=404, detail="兑换码不存在")
    code.is_active = body.is_active
    await db.flush()
    return code_out(code)


@router.put("/codes/{code_id}", response_model=RedeemCodeOut)
async def update_code(
    code_id: uuid.UUID, body: UpdateRedeemCodeRequest,
    admin: Annotated[User, Depends(get_current_admin)], db: Annotated[AsyncSession, Depends(get_db)],
):
    result = await db.execute(select(RedeemCode).where(RedeemCode.id == code_id).with_for_update().options(
        selectinload(RedeemCode.creator), selectinload(RedeemCode.records).selectinload(RedeemRecord.user)))
    code = result.scalar_one_or_none()
    if code is None:
        raise HTTPException(status_code=404, detail={"code": "redeem_code_not_found"})
    # Historical redemptions and granted balances must never be rewritten.
    if body.max_uses < code.used_count or (code.used_count and body.credits != code.credits):
        raise HTTPException(status_code=409, detail={"code": "redeem_code_used"})
    code.credits = body.credits
    code.max_uses = body.max_uses
    await db.flush()
    return code_out(code)


@router.delete("/codes/{code_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_code(
    code_id: uuid.UUID, admin: Annotated[User, Depends(get_current_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    code = await db.get(RedeemCode, code_id)
    if code is None:
        raise HTTPException(status_code=404, detail="兑换码不存在")
    if code.used_count > 0:
        raise HTTPException(status_code=400, detail="已被兑换的兑换码不能删除")
    await db.delete(code)
