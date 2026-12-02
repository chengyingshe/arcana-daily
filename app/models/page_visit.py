from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Index, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class PageVisit(Base):
    __tablename__ = "page_visits"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    visitor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    path: Mapped[str] = mapped_column(String(255), nullable=False)
    utm_source: Mapped[str] = mapped_column(String(120), default="", server_default="")
    utm_medium: Mapped[str] = mapped_column(String(120), default="", server_default="")
    utm_campaign: Mapped[str] = mapped_column(String(120), default="", server_default="")
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index("ix_page_visits_visitor_id", "visitor_id"),
        Index("ix_page_visits_created_at", "created_at"),
    )
