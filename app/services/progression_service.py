from __future__ import annotations

import math
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Achievement, DiscoveredCard, HiddenCard, User, UserCard
from app.services.v28_service import add_stardust
from app.services.public_profile import public_nickname

RARITY_POINTS = {"common": 1, "uncommon": 3, "rare": 8, "epic": 20, "legendary": 50, "hidden": 120}
MILESTONES = {
    "collection_10": (50, "10%"),
    "collection_30": (100, "30%"),
    "collection_50": (200, "50%"),
    "collection_80": (400, "80%"),
    "collection_100": (1000, "100%"),
    "first_legendary": (100, "legendary"),
    "first_hidden": (300, "hidden"),
    "first_genesis": (500, "genesis"),
    "major_arcana": (300, "major"),
}


def card_points(rarity: str, foil: bool = False) -> int:
    base = RARITY_POINTS.get(rarity, 0)
    return base + (math.ceil(base * 0.5) if foil else 0)


def _card_catalog(base_cards: list[dict], discovered=(), hidden=()) -> dict[str, dict]:
    catalog = {c["slug"]: c for c in base_cards}
    catalog.update({c.slug: {**c.data, "rarity": c.rarity, "is_discovered": True} for c in discovered})
    catalog.update({c.slug: {**c.data, "rarity": "hidden", "is_hidden": True} for c in hidden})
    return catalog


async def award_achievements(db: AsyncSession, user: User, base_cards: list[dict]) -> list[dict]:
    # Serialize milestone evaluation per user. This protects the achievement PK and
    # its stardust reward even when two draw requests finish concurrently.
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"achievement:{user.id}"})
    rows = list((await db.execute(select(UserCard).where(UserCard.user_id == user.id))).scalars())
    discovered = list((await db.execute(select(DiscoveredCard).where(DiscoveredCard.status == "active"))).scalars())
    hidden = list((await db.execute(select(HiddenCard).where(HiddenCard.active.is_(True), HiddenCard.first_discovered_at.is_not(None)))).scalars())
    catalog = _card_catalog(base_cards, discovered, hidden)
    total = len(catalog)
    completion = (100 * len(rows) / total) if total else 0
    owned = {row.card_slug for row in rows}
    eligible: list[str] = []
    for threshold in (10, 30, 50, 80, 100):
        if completion >= threshold:
            eligible.append(f"collection_{threshold}")
    if any(catalog.get(slug, {}).get("rarity") == "legendary" for slug in owned): eligible.append("first_legendary")
    if any(catalog.get(slug, {}).get("rarity") == "hidden" for slug in owned): eligible.append("first_hidden")
    if any(catalog.get(slug, {}).get("is_discovered") for slug in owned): eligible.append("first_genesis")
    major = {slug for slug, card in catalog.items() if card.get("arcana") == "major" and not card.get("is_discovered") and not card.get("is_hidden")}
    if major and major <= owned: eligible.append("major_arcana")

    existing = set((await db.execute(select(Achievement.code).where(Achievement.user_id == user.id))).scalars())
    awarded = []
    for code in eligible:
        if code in existing:
            continue
        amount, title = MILESTONES[code]
        # The achievement primary key is the transaction-level idempotency guard.
        db.add(Achievement(user_id=user.id, code=code, stardust_awarded=amount))
        await db.flush()
        balance = await add_stardust(db, user.id, amount, f"milestone:{code}", kind="milestone", idempotency_key=f"milestone:{code}")
        awarded.append({"code": code, "title": title, "stardust": amount, "balance": balance})
        existing.add(code)
    return awarded


async def achievement_status(db: AsyncSession, user: User, base_cards: list[dict]) -> dict:
    rows = list((await db.execute(select(UserCard).where(UserCard.user_id == user.id))).scalars())
    discovered = list((await db.execute(select(DiscoveredCard).where(DiscoveredCard.status == "active"))).scalars())
    hidden = list((await db.execute(select(HiddenCard).where(HiddenCard.active.is_(True), HiddenCard.first_discovered_at.is_not(None)))).scalars())
    total = len(_card_catalog(base_cards, discovered, hidden))
    completion = round(100 * len(rows) / total, 2) if total else 0
    earned = list((await db.execute(select(Achievement).where(Achievement.user_id == user.id).order_by(Achievement.awarded_at))).scalars())
    next_threshold = next((x for x in (10, 30, 50, 80, 100) if completion < x), None)
    return {"earned": [{"code": x.code, "stardust": x.stardust_awarded, "awarded_at": x.awarded_at} for x in earned],
            "completion": completion, "next_collection_milestone": next_threshold}


async def leaderboard(db: AsyncSession, board_type: str, current_user: User | None, base_cards: list[dict]) -> dict:
    users = list((await db.execute(select(User).where(User.is_active.is_(True)))).scalars())
    cards = list((await db.execute(select(UserCard))).scalars())
    discovered = list((await db.execute(select(DiscoveredCard).where(DiscoveredCard.status == "active"))).scalars())
    hidden = list((await db.execute(select(HiddenCard).where(HiddenCard.active.is_(True)))).scalars())
    catalog = _card_catalog(base_cards, discovered, hidden)
    by_user: dict = {u.id: [] for u in users}
    for row in cards: by_user.setdefault(row.user_id, []).append(row)
    user_seq = {u.id: i + 1 for i, u in enumerate(sorted(users, key=lambda x: (x.created_at or datetime.min.replace(tzinfo=timezone.utc), str(x.id))))}
    now = datetime.now(ZoneInfo("Asia/Shanghai")); month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    entries = []
    for user in users:
        owned = by_user.get(user.id, [])
        if board_type in ("collection", "monthly"):
            scoped = owned if board_type == "collection" else [x for x in owned if x.first_obtained_at and x.first_obtained_at >= month_start]
            # Monthly points are based on cards first added this month. Foil bonus is
            # included only when the user's first/only copy is foil; later foil
            # upgrades cannot be dated with the current user_cards schema.
            score = sum(card_points(catalog.get(x.card_slug, {}).get("rarity", "common"), x.foil_count > 0 and (board_type == "collection" or x.count == 1)) for x in scoped)
            tie = len(scoped)
        elif board_type == "discoverer":
            mine = [x for x in discovered if x.discoverer_id == user.id]
            score = len(mine)
            slugs = {x.slug for x in mine}
            tie = sum(max(0, x.count - (1 if x.user_id == user.id else 0)) for x in cards if x.card_slug in slugs)
        else:
            mine = [x for x in owned if catalog.get(x.card_slug, {}).get("rarity") == "hidden"]
            score = len(mine)
            first = min((x.first_obtained_at for x in mine), default=datetime.max.replace(tzinfo=timezone.utc))
            tie = -first.timestamp() if mine else float("-inf")
        if score > 0:
            public_name = public_nickname(user, user_seq[user.id])
            entries.append({"user_id": str(user.id), "name": public_name or f"星尘旅人 #{user_seq[user.id]}", "score": score, "tie": tie})
    entries.sort(key=lambda x: (-x["score"], -x["tie"], x["user_id"]))
    for rank, item in enumerate(entries, 1): item["rank"] = rank
    mine = next((dict(x) for x in entries if current_user and x["user_id"] == str(current_user.id)), None)
    public = [{k: v for k, v in x.items() if k not in ("user_id", "tie")} for x in entries[:100]]
    if mine: mine = {k: v for k, v in mine.items() if k not in ("user_id", "tie")}
    return {"type": board_type, "items": public, "me": mine, "generated_at": datetime.now(timezone.utc)}
