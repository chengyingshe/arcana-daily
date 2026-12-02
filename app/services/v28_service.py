from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import DrawSequence, StardustLedger, UserCard, UserPity

STARDUST = {"common": 5, "uncommon": 10, "rare": 25, "epic": 60, "legendary": 150, "hidden": 300}
BOOST_COSTS = {"resonance": 100, "rare": 300, "gate": 1000}


def is_pro(user) -> bool:
    return bool(user and getattr(user, "plan", "free") == "pro")


async def next_sequence(db: AsyncSession, user_key: str, day: date, kind: str) -> int:
    row = (await db.execute(select(DrawSequence).where(
        DrawSequence.user_key == user_key, DrawSequence.local_date == day,
        DrawSequence.kind == kind).with_for_update())).scalar_one_or_none()
    if row is None:
        row = DrawSequence(user_key=user_key, local_date=day, kind=kind, sequence=1)
        db.add(row)
    else:
        row.sequence += 1
    await db.flush()
    return row.sequence


async def locked_pity(db: AsyncSession, user_id) -> UserPity:
    row = (await db.execute(select(UserPity).where(UserPity.user_id == user_id).with_for_update())).scalar_one_or_none()
    if row is None:
        row = UserPity(user_id=user_id)
        db.add(row)
        await db.flush()
    return row


async def add_stardust(db: AsyncSession, user_id, amount: int, reason: str, *, kind: str | None = None,
                       idempotency_key: str | None = None) -> int:
    # Lock the user's balance before checking the key so concurrent requests cannot
    # both observe a missing reward and then race on the unique index.
    pity = await locked_pity(db, user_id)
    if idempotency_key:
        existing = (await db.execute(select(StardustLedger).where(
            StardustLedger.user_id == user_id,
            StardustLedger.idempotency_key == idempotency_key))).scalar_one_or_none()
        if existing:
            return existing.balance_after
    new_balance = pity.stardust_balance + amount
    if new_balance < 0:
        raise ValueError("insufficient_stardust")
    pity.stardust_balance = new_balance
    db.add(StardustLedger(user_id=user_id, delta=amount, reason=reason, kind=kind,
                          idempotency_key=idempotency_key, balance_after=new_balance))
    return new_balance


async def buy_boost(db: AsyncSession, user_id, boost: str) -> int:
    if boost not in BOOST_COSTS:
        raise ValueError("invalid_boost")
    pity = await locked_pity(db, user_id)
    if pity.next_boost:
        raise ValueError("boost_already_armed")
    cost = BOOST_COSTS[boost]
    if pity.stardust_balance < cost:
        raise ValueError("insufficient_stardust")
    pity.stardust_balance -= cost
    pity.next_boost = boost
    db.add(StardustLedger(user_id=user_id, delta=-cost, reason=f"boost:{boost}", balance_after=pity.stardust_balance))
    return pity.stardust_balance


async def record_card(db: AsyncSession, user, card_slug: str, rarity: str, foil: bool) -> tuple[bool, int]:
    row = (await db.execute(select(UserCard).where(UserCard.user_id == user.id,
        UserCard.card_slug == card_slug).with_for_update())).scalar_one_or_none()
    if row is None:
        db.add(UserCard(user_id=user.id, card_slug=card_slug, count=1, foil_count=1 if foil else 0))
        return True, 0
    row.count += 1
    if foil:
        row.foil_count += 1
    reward = STARDUST.get(rarity, 0) * (2 if foil else 1) * (2 if is_pro(user) else 1)
    await add_stardust(db, user.id, reward, f"duplicate:{card_slug}{':foil' if foil else ''}")
    return False, reward


async def award_daily_first(db: AsyncSession, user, day: date) -> int:
    reason = f"daily_first:{day.isoformat()}"
    exists = (await db.execute(select(StardustLedger.id).where(
        StardustLedger.user_id == user.id, StardustLedger.reason == reason))).scalar_one_or_none()
    if exists:
        return 0
    amount = 20 if is_pro(user) else 10
    await add_stardust(db, user.id, amount, reason, kind="daily_first", idempotency_key=reason)
    return amount


def shanghai_today() -> date:
    return datetime.now(ZoneInfo("Asia/Shanghai")).date()
