from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CreditTransaction, RedeemCode, RedeemRecord, User


class RedeemError(ValueError):
    pass


def normalize_code(code: str) -> str:
    return code.strip().upper()


def generate_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    part = lambda: "".join(secrets.choice(alphabet) for _ in range(4))
    return f"TRYON-{part()}-{part()}"


async def redeem_code(db: AsyncSession, *, user_id, raw_code: str) -> tuple[int, int]:
    # Lock code first, then user: all redemption paths use this order.
    result = await db.execute(
        select(RedeemCode).where(RedeemCode.code == normalize_code(raw_code)).with_for_update()
    )
    code = result.scalar_one_or_none()
    if code is None:
        raise RedeemError("兑换码不存在")
    if not code.is_active:
        raise RedeemError("兑换码已停用")
    now = datetime.now(timezone.utc)
    if code.expires_at is not None and code.expires_at <= now:
        raise RedeemError("兑换码已过期")
    if code.used_count >= code.max_uses:
        raise RedeemError("兑换码已兑完")
    existing = await db.execute(
        select(RedeemRecord.id).where(
            RedeemRecord.user_id == user_id, RedeemRecord.code_id == code.id
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise RedeemError("你已兑过此兑换码")

    user = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one()
    user.credits += code.credits
    code.used_count += 1
    db.add(RedeemRecord(user_id=user.id, code_id=code.id, credits=code.credits))
    db.add(CreditTransaction(
        user_id=user.id, amount=code.credits, balance_after=user.credits, kind="redeem"
    ))
    await db.flush()
    return code.credits, user.credits
