from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PageVisit, User

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _shanghai_day_bounds(day: date) -> tuple[datetime, datetime]:
    start_local = datetime.combine(day, time.min, tzinfo=SHANGHAI)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


async def record_visit(db: AsyncSession, visitor_id: str, path: str) -> bool:
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=30)
    existing = await db.scalar(
        select(PageVisit.id)
        .where(
            PageVisit.visitor_id == visitor_id,
            PageVisit.path == path,
            PageVisit.created_at >= cutoff,
        )
        .limit(1)
    )
    if existing is not None:
        return False

    db.add(PageVisit(visitor_id=visitor_id, path=path))
    await db.flush()
    return True


async def get_public_stats(db: AsyncSession) -> dict[str, int]:
    today = datetime.now(SHANGHAI).date()
    start, end = _shanghai_day_bounds(today)
    total_visits = await db.scalar(select(func.count(PageVisit.id)))
    today_visits = await db.scalar(
        select(func.count(PageVisit.id)).where(
            PageVisit.created_at >= start, PageVisit.created_at < end
        )
    )
    return {
        "total_visits": int(total_visits or 0),
        "today_visits": int(today_visits or 0),
    }


async def get_admin_stats(db: AsyncSession) -> dict:
    today = datetime.now(SHANGHAI).date()
    trend_start_day = today - timedelta(days=29)
    trend_start, tomorrow_start = _shanghai_day_bounds(trend_start_day)[0], _shanghai_day_bounds(today)[1]
    today_start, today_end = _shanghai_day_bounds(today)

    registered_users = await db.scalar(select(func.count(User.id)))
    public_stats = await get_public_stats(db)
    today_visitors = await db.scalar(
        select(func.count(distinct(PageVisit.visitor_id))).where(
            PageVisit.created_at >= today_start, PageVisit.created_at < today_end
        )
    )

    local_date = func.date(func.timezone("Asia/Shanghai", PageVisit.created_at))
    trend_rows = (
        await db.execute(
            select(
                local_date.label("day"),
                func.count(PageVisit.id).label("visits"),
                func.count(distinct(PageVisit.visitor_id)).label("visitors"),
            )
            .where(
                PageVisit.created_at >= trend_start,
                PageVisit.created_at < tomorrow_start,
            )
            .group_by(local_date)
            .order_by(local_date)
        )
    ).all()
    trend_by_day = {
        row.day: {"visits": int(row.visits), "visitors": int(row.visitors)}
        for row in trend_rows
    }
    daily_trend = []
    for offset in range(30):
        day = trend_start_day + timedelta(days=offset)
        counts = trend_by_day.get(day, {"visits": 0, "visitors": 0})
        daily_trend.append({"date": day, **counts})

    top_rows = (
        await db.execute(
            select(PageVisit.path, func.count(PageVisit.id).label("visits"))
            .group_by(PageVisit.path)
            .order_by(func.count(PageVisit.id).desc(), PageVisit.path.asc())
            .limit(10)
        )
    ).all()

    return {
        "registered_users": int(registered_users or 0),
        **public_stats,
        "today_visitors": int(today_visitors or 0),
        "daily_trend": daily_trend,
        "top_pages": [
            {"path": row.path, "visits": int(row.visits)} for row in top_rows
        ],
    }
