from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field, ConfigDict
from typing import Literal


class AttributionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    utm_source: str = Field(default="", max_length=120)
    utm_medium: str = Field(default="", max_length=120)
    utm_campaign: str = Field(default="", max_length=120)


class ShareEventRequest(AttributionInput):
    visitor_id: str = Field(..., min_length=1, max_length=64)
    event: Literal["share_click", "share_image_download", "share_link_copy"]
    age_confirmed: bool = False
    crisis: bool = False


class TrackVisitRequest(AttributionInput):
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
