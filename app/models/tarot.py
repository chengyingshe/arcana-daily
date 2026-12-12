from __future__ import annotations
import uuid
from datetime import datetime
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base

class Card(Base):
    __tablename__="cards"
    slug: Mapped[str]=mapped_column(String(80),primary_key=True)
    data: Mapped[dict]=mapped_column(JSONB,nullable=False)

class DailyDraw(Base):
    __tablename__="daily_draws"
    id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),primary_key=True,default=uuid.uuid4)
    user_id: Mapped[uuid.UUID|None]=mapped_column(UUID(as_uuid=True),ForeignKey("users.id",ondelete="CASCADE"),index=True)
    device_id: Mapped[str|None]=mapped_column(String(128),index=True)
    local_date: Mapped[Date]=mapped_column(Date,nullable=False)
    card_slug: Mapped[str]=mapped_column(String(80),nullable=False)
    odds_table: Mapped[str]=mapped_column(String(16),server_default="free-v1")
    source: Mapped[str]=mapped_column(String(10),default="web")
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now())
    __table_args__=(UniqueConstraint("user_id","local_date",name="uq_daily_user_date"),UniqueConstraint("device_id","local_date",name="uq_daily_device_date"),)

class Reading(Base):
    __tablename__="readings"
    id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),primary_key=True,default=uuid.uuid4)
    user_id: Mapped[uuid.UUID|None]=mapped_column(UUID(as_uuid=True),ForeignKey("users.id",ondelete="CASCADE"),index=True)
    device_id: Mapped[str|None]=mapped_column(String(128),index=True)
    type: Mapped[str]=mapped_column(String(20),nullable=False)
    # Daily replays must be scoped to the draw's local calendar date.
    local_date: Mapped[Date|None]=mapped_column(Date,index=True)
    cards: Mapped[list]=mapped_column(JSONB,nullable=False)
    question: Mapped[str|None]=mapped_column(String(500))
    content: Mapped[str]=mapped_column(Text,nullable=False)
    # Historical records remain NULL: do not invent their generation language.
    lang: Mapped[str|None]=mapped_column(String(8),nullable=True)
    source: Mapped[str]=mapped_column(String(10),default="web")
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now())

class DayCard(Base):
    __tablename__="day_cards"
    id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),primary_key=True,default=uuid.uuid4)
    user_id: Mapped[uuid.UUID|None]=mapped_column(UUID(as_uuid=True),ForeignKey("users.id",ondelete="CASCADE"),index=True)
    device_id: Mapped[str|None]=mapped_column(String(128),index=True)
    local_date: Mapped[Date]=mapped_column(Date,nullable=False)
    summary_hash: Mapped[str]=mapped_column(String(64),index=True)
    lang: Mapped[str]=mapped_column(String(8),default="en")
    card_name_en: Mapped[str|None]=mapped_column(String(120)); card_name_zh: Mapped[str|None]=mapped_column(String(120))
    name_local: Mapped[str|None]=mapped_column(String(120))
    epithet_en: Mapped[str|None]=mapped_column(String(200)); epithet_zh: Mapped[str|None]=mapped_column(String(200))
    archetype_slug: Mapped[str|None]=mapped_column(String(80)); image_path: Mapped[str|None]=mapped_column(String(500))
    reading: Mapped[str|None]=mapped_column(Text); reflection: Mapped[str|None]=mapped_column(Text)
    source: Mapped[str]=mapped_column(String(10),default="web"); status: Mapped[str]=mapped_column(String(20),default="pending")
    error: Mapped[str|None]=mapped_column(String(500)); charged: Mapped[bool]=mapped_column(Boolean,default=False)
    odds_table: Mapped[str]=mapped_column(String(16),server_default="free-v1")
    rarity: Mapped[str|None]=mapped_column(String(16))
    ledger_serial: Mapped[int|None]=mapped_column(Integer); ledger_hash: Mapped[str|None]=mapped_column(String(64))
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now()); finished_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True))

class ApiKey(Base):
    __tablename__="api_keys"
    id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),primary_key=True,default=uuid.uuid4)
    user_id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),ForeignKey("users.id",ondelete="CASCADE"),index=True)
    key_hash: Mapped[str]=mapped_column(String(64),unique=True,index=True); key_prefix: Mapped[str]=mapped_column(String(16))
    name: Mapped[str]=mapped_column(String(100)); created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now())
    last_used_at: Mapped[datetime|None]=mapped_column(DateTime(timezone=True)); revoked: Mapped[bool]=mapped_column(Boolean,default=False)

class Event(Base):
    __tablename__="events"
    id: Mapped[uuid.UUID]=mapped_column(UUID(as_uuid=True),primary_key=True,default=uuid.uuid4)
    user_id: Mapped[uuid.UUID|None]=mapped_column(UUID(as_uuid=True),ForeignKey("users.id",ondelete="SET NULL")); device_id: Mapped[str|None]=mapped_column(String(128))
    event: Mapped[str]=mapped_column(String(80)); props: Mapped[dict]=mapped_column(JSONB,default=dict); created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now())
