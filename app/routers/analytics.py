from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_current_admin, get_current_user_optional
from app.models import User
from app.schemas.analytics import (
    AdminAnalyticsStatsOut,
    PublicStatsOut,
    TrackVisitRequest,
)
from app.services.analytics_service import (
    get_admin_stats,
    get_public_stats,
    record_visit,
)

router = APIRouter(prefix="/analytics", tags=["analytics"])


def _is_public_path(path: str) -> bool:
    return path.startswith("/") and not path.startswith(("/admin", "/api"))


@router.post("/track", response_model=PublicStatsOut)
async def track(
    body: TrackVisitRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if not _is_public_path(body.path):
        raise HTTPException(status_code=400, detail="Only public paths can be tracked")
    await record_visit(db, body.visitor_id, body.path, body.model_dump())
    return await get_public_stats(db)


@router.get("/stats/public", response_model=PublicStatsOut)
async def public_stats(db: Annotated[AsyncSession, Depends(get_db)]):
    return await get_public_stats(db)


@router.get("/stats", response_model=AdminAnalyticsStatsOut)
async def admin_stats(
    admin: Annotated[User, Depends(get_current_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await get_admin_stats(db)


from datetime import date, datetime
from app.schemas.analytics import ShareEventRequest
from app.services.analytics_service import record_event, get_daily_metrics, SHANGHAI


@router.post("/events", status_code=202)
async def share_event(body: ShareEventRequest,
                      db: Annotated[AsyncSession, Depends(get_db)],
                      user: Annotated[User | None, Depends(get_current_user_optional)]):
    if not body.age_confirmed or body.crisis:
        return {"recorded": False}
    await record_event(db, body.visitor_id, body.event, user.id if user else None, body.model_dump())
    return {"recorded": True}


@router.get("/stats/daily")
async def daily_metrics(admin: Annotated[User, Depends(get_current_admin)],
                        db: Annotated[AsyncSession, Depends(get_db)], day: date | None = None):
    return await get_daily_metrics(db, day or datetime.now(SHANGHAI).date())
