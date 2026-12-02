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


async def record_visit(db: AsyncSession, visitor_id: str, path: str, utm=None) -> bool:
    attribution = await first_touch(db, visitor_id, utm)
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

    db.add(PageVisit(visitor_id=visitor_id, path=path, **attribution))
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


SHARE_EVENTS = ("share_click", "share_image_download", "share_link_copy")


async def first_touch(db, visitor_id, utm=None):
    """A database-atomic insert makes even simultaneous landing requests first-touch."""
    from sqlalchemy.dialects.postgresql import insert
    from app.models.analytics import VisitorAttribution
    values = {key: (utm or {}).get(key, "") or "" for key in ("utm_source", "utm_medium", "utm_campaign")}
    await db.execute(insert(VisitorAttribution).values(visitor_id=visitor_id, **values).on_conflict_do_nothing(index_elements=["visitor_id"]))
    row = await db.get(VisitorAttribution, visitor_id)
    return {key: getattr(row, key) for key in values}


async def record_event(db, visitor_id, event, user_id=None, utm=None):
    from app.models.analytics import AnalyticsEvent
    # Legacy authenticated generation callers may supply IDs longer than the
    # analytics column (their reading row does not persist device_id). Preserve
    # acceptance without truncation collisions or moving validation ahead of crisis.
    if len(visitor_id) > 128:
        import hashlib
        visitor_id = "long-id:" + hashlib.sha256(visitor_id.encode()).hexdigest()
    attribution = await first_touch(db, visitor_id, utm)
    db.add(AnalyticsEvent(visitor_id=visitor_id, user_id=user_id, event=event, **attribution))
    await db.flush()


async def get_daily_metrics(db, day):
    """Shanghai calendar day; authenticated people dedupe across devices."""
    from sqlalchemy import String, case, cast
    from app.models.analytics import AnalyticsEvent as E
    start, end = _shanghai_day_bounds(day)
    person = case((E.user_id.is_not(None), "user:" + cast(E.user_id, String)), else_="visitor:" + E.visitor_id)
    bounds = (E.created_at >= start, E.created_at < end)
    async def people(events):
        return int(await db.scalar(select(func.count(distinct(person))).where(*bounds, E.event.in_(events))) or 0)
    numerator = await people(SHARE_EVENTS)
    denominator = await people(("draw_completed",))
    counts = dict((await db.execute(select(E.event, func.count()).where(*bounds).group_by(E.event))).all())
    sources = {}
    visits = (await db.execute(select(PageVisit.utm_source, func.count(), func.count(distinct(PageVisit.visitor_id))).where(PageVisit.created_at >= start, PageVisit.created_at < end).group_by(PageVisit.utm_source))).all()
    for source, count, visitors in visits:
        sources[source] = {"visits": count, "visitors": visitors, "completed_draws": 0, "shares": 0}
    rows = (await db.execute(select(E.utm_source, E.event, func.count()).where(*bounds).group_by(E.utm_source, E.event))).all()
    for source, event, count in rows:
        entry = sources.setdefault(source, {"visits": 0, "visitors": 0, "completed_draws": 0, "shares": 0})
        if event == "draw_completed": entry["completed_draws"] += count
        elif event in SHARE_EVENTS: entry["shares"] += count
    return {"date": day, "timezone": "Asia/Shanghai", "share_people": numerator, "completed_draw_people": denominator,
            "share_rate": numerator / denominator if denominator else None,
            "definition": "distinct daily sharers (user_id else visitor_id) / distinct daily successful draw people (user_id else visitor_id); no cohort intersection; zero denominator=null; successful reading or day-card persistence",
            "events": {event: counts.get(event, 0) for event in (*SHARE_EVENTS, "draw_completed")},
            "by_utm_source": [{"utm_source": source, **values} for source, values in sorted(sources.items())]}
