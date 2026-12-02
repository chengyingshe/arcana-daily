from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Subscription, User


async def get_subscription(db: AsyncSession, user_id) -> Subscription | None:
    return (
        await db.execute(select(Subscription).where(Subscription.user_id == user_id))
    ).scalar_one_or_none()


def subscription_is_pro(subscription: Subscription | None, now: datetime | None = None) -> bool:
    if not subscription or subscription.plan != "pro":
        return False
    if subscription.status == "active":
        return True
    if subscription.status != "cancelled" or not subscription.current_period_end:
        return False
    now = now or datetime.now(timezone.utc)
    end = subscription.current_period_end
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    return end > now


async def user_is_pro(db: AsyncSession, user: User | None) -> bool:
    if not user:
        return False
    # The legacy plan field remains useful for administrator-granted Pro access.
    if user.plan == "pro":
        return True
    return subscription_is_pro(await get_subscription(db, user.id))


async def sync_user_plan(db: AsyncSession, user: User, subscription: Subscription | None) -> None:
    user.plan = "pro" if subscription_is_pro(subscription) else "free"
