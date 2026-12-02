from __future__ import annotations

import uuid
from datetime import date, datetime
from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base


class DrawSequence(Base):
    __tablename__ = "draw_sequences"
    user_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    local_date: Mapped[date] = mapped_column(Date, primary_key=True)
    kind: Mapped[str] = mapped_column(String(24), primary_key=True)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class UserPity(Base):
    __tablename__ = "user_pity"
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    since_rare: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    since_epic: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    since_genesis: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stardust_balance: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_boost: Mapped[str | None] = mapped_column(String(32))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DiscoveredCard(Base):
    __tablename__ = "discovered_cards"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    data: Mapped[dict] = mapped_column(JSONB, nullable=False)
    rarity: Mapped[str] = mapped_column(String(20), nullable=False)
    card_type: Mapped[str] = mapped_column(String(40), nullable=False)
    discoverer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True)
    image_path: Mapped[str] = mapped_column(String(500), nullable=False)
    serial: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class HiddenCard(Base):
    __tablename__ = "hidden_cards"
    slug: Mapped[str] = mapped_column(String(100), primary_key=True)
    data: Mapped[dict] = mapped_column(JSONB, nullable=False)
    image_path: Mapped[str] = mapped_column(String(500), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    seasonal_month: Mapped[str | None] = mapped_column(String(7), index=True)
    first_discoverer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    first_discovered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserCard(Base):
    __tablename__ = "user_cards"
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    card_slug: Mapped[str] = mapped_column(String(100), primary_key=True)
    first_obtained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    foil_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class StardustLedger(Base):
    __tablename__ = "stardust_ledger"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    delta: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str | None] = mapped_column(String(32), index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(120))
    balance_after: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (UniqueConstraint("user_id", "idempotency_key", name="uq_stardust_user_idempotency"),)


class DailyDiscoveryCounter(Base):
    __tablename__ = "daily_discovery_counters"
    local_date: Mapped[date] = mapped_column(Date, primary_key=True)
    reserved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True)
    device_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    entry_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    card_slug: Mapped[str] = mapped_column(String(100), nullable=False)
    reversed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sequence: Mapped[int | None] = mapped_column(Integer)
    payload_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MerkleRoot(Base):
    __tablename__ = "merkle_roots"
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    root: Mapped[str] = mapped_column(String(64), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    anchor_type: Mapped[str | None] = mapped_column(String(40))
    anchor_ref: Mapped[str | None] = mapped_column(String(300))
    anchored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Achievement(Base):
    __tablename__ = "achievements"
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    code: Mapped[str] = mapped_column(String(50), primary_key=True)
    awarded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    stardust_awarded: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
