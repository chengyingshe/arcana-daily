from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field


class TrackVisitRequest(BaseModel):
    visitor_id: str = Field(..., min_length=1, max_length=64)
    path: str = Field(..., min_length=1, max_length=255)


class PublicStatsOut(BaseModel):
    total_visits: int
    today_visits: int


class DailyTrendOut(BaseModel):
    date: date
    visits: int
    visitors: int


class TopPageOut(BaseModel):
    path: str
    visits: int


class AdminAnalyticsStatsOut(PublicStatsOut):
    registered_users: int
    today_visitors: int
    daily_trend: list[DailyTrendOut]
    top_pages: list[TopPageOut]
