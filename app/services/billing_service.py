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
    if subscription.status not in {"cancelled", "canceled"} or not subscription.current_period_end:
        return False
    now = now or datetime.now(timezone.utc)
    end = subscription.current_period_end
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    return end > now


async def user_is_pro(db: AsyncSession, user: User | None) -> bool:
    if not user:
        return False
    # A subscription is authoritative, including cancellation expiry. Never let
    # the denormalized users.plan cache resurrect an expired paid subscription.
    subscription = await get_subscription(db, user.id)
    return subscription_is_pro(subscription) if subscription else user.plan == "pro"


async def sync_user_plan(db: AsyncSession, user: User, subscription: Subscription | None) -> None:
    user.plan = "pro" if subscription_is_pro(subscription) else "free"


def day_bounds(now=None):
    from datetime import time, timedelta
    from zoneinfo import ZoneInfo
    zone = ZoneInfo("Asia/Shanghai")
    now = now or datetime.now(timezone.utc)
    start = datetime.combine(now.astimezone(zone).date(), time.min, zone)
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)


async def lock_allowance(db, user_id):
    from sqlalchemy import text
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"allowance:{user_id}"})


async def usage_limits(db, user, *, bounds=None):
    from sqlalchemy import func
    from app.config import settings
    from app.models import DayCard, Reading
    from app.models.billing import GenerationReservation
    start, end = bounds or day_bounds()
    exempt = user.role == "admin"
    pro = await user_is_pro(db, user)
    limits = {"daily": {"limit": None, "used": 0, "pending": 0, "remaining": None, "reset_at": end.isoformat()}}
    day_limit = settings.PRO_DAY_CARD_DAILY_LIMIT if pro else settings.FREE_DAY_CARD_DAILY_LIMIT
    spread_limit = settings.PRO_SPREAD_DAILY_LIMIT if pro else settings.FREE_SPREAD_DAILY_LIMIT
    for feature, model, maximum in (("day_card", DayCard, day_limit), ("spread", Reading, spread_limit)):
        filters = [model.user_id == user.id]
        if feature == "day_card":
            filters += [model.status == "done", model.finished_at >= start, model.finished_at < end]
        else:
            filters += [model.type == "spread", model.created_at >= start, model.created_at < end]
        used = (await db.execute(select(func.count(model.id)).where(*filters))).scalar_one()
        # Include previous-day in-flight work: it may complete today.
        pending = (await db.execute(select(func.count(GenerationReservation.id)).where(
            GenerationReservation.user_id == user.id, GenerationReservation.feature == feature,
            GenerationReservation.status == "pending"))).scalar_one()
        limit = None if exempt else maximum
        limits[feature] = {"limit": limit, "used": used, "pending": pending,
                           "remaining": max(0, limit-used-pending) if limit is not None else None,
                           "reset_at": end.isoformat()}
    return {"limits": limits, "admin_exempt": exempt, "plan": "pro" if pro else "free"}


async def reserve_generation(db, user, feature, *, bounds=None):
    from fastapi import HTTPException
    from app.models.billing import GenerationReservation
    await lock_allowance(db, user.id)
    allowance = await usage_limits(db, user, bounds=bounds)
    usage = allowance["limits"][feature]
    if usage["remaining"] == 0:
        upgrade = allowance["plan"] == "free"
        raise HTTPException(402, {"code": "free_limit_reached", "feature": feature, **usage,
                                  "upgrade": upgrade, "upgrade_url": "/api/v1/billing/checkout" if upgrade else None})
    reservation = GenerationReservation(user_id=user.id, feature=feature, status="pending")
    db.add(reservation)
    await db.flush()
    return reservation.id


async def finish_generation(db, reservation_id, success):
    from app.models.billing import GenerationReservation
    if reservation_id is None:
        return
    row = await db.get(GenerationReservation, reservation_id)
    if row:
        await lock_allowance(db, row.user_id)
        row.status = "done" if success else "failed"


async def recover_interrupted_generations(db: AsyncSession) -> dict[str, int]:
    """Deployment recovery, ONLY after all old generation workers have stopped.

    Do not run from each ASGI worker's startup or on a rolling deployment: a
    surviving worker could finish work whose allowance has been reassigned.
    Run once in the stop-old-workers / start-new-workers maintenance window.
    This leaves committed draw/ledger history untouched and does not refund
    credits: the release is exclusively subscription allowance recovery.
    """
    from sqlalchemy import update
    from app.models import DayCard
    from app.models.billing import GenerationReservation
    reservations = await db.execute(update(GenerationReservation).where(
        GenerationReservation.status == "pending"
    ).values(status="failed"))
    jobs = await db.execute(update(DayCard).where(
        DayCard.status == "pending", DayCard.user_id.is_not(None),
        DayCard.charged.is_(False),
    ).values(status="failed", error="generation_interrupted_by_restart",
             finished_at=datetime.now(timezone.utc)))
    return {"reservations_released": reservations.rowcount,
            "jobs_failed": jobs.rowcount}
