#!/usr/bin/env python3
"""Recompute collection leaderboard scores directly from user_cards and card catalogs."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import select

from app.database import async_session_factory
from app.models import User, UserCard
from app.services.progression_service import leaderboard

CARDS = json.loads((ROOT / "data/cards.json").read_text())


async def main():
    async with async_session_factory() as db:
        result = await leaderboard(db, "collection", None, CARDS)
        users = (await db.execute(select(User))).scalars().all()
        count = (await db.execute(select(UserCard))).scalars().all()
        print(f"users={len(users)} user_cards={len(count)} ranked={len(result['items'])}")
        for row in result["items"]:
            print(f"{row['rank']:>3}  {row['score']:>6}  {row['name']}")


if __name__ == "__main__":
    asyncio.run(main())
