#!/usr/bin/env python3
"""Generate one seasonal hidden card for a YYYY-MM month.

Run inside the application environment, e.g.:
  python scripts/gen_seasonal.py 2027-01
The script is idempotent and uses SUB2API_KEY without printing it.
"""
import asyncio, sys
from datetime import date
from app.database import async_session_factory
from app.models import HiddenCard
from app.services.discovery_service import _concept, _image, _valid

async def main(month: str):
    if len(month) != 7 or month[4] != "-": raise SystemExit("month must be YYYY-MM")
    async with async_session_factory() as db:
        from sqlalchemy import select
        existing=(await db.execute(select(HiddenCard).where(HiddenCard.seasonal_month==month))).scalar_one_or_none()
        if existing:
            print(f"seasonal card already exists for {month}: {existing.slug}");return
        concept=await _concept("hidden", ["seasonal-hidden"])
        if not _valid(concept):raise RuntimeError("generated concept failed validation")
        path=await _image(concept["image_prompt"],concept["slug"])
        concept["rarity"]="hidden"
        db.add(HiddenCard(slug=concept["slug"],data=concept,image_path=path,seasonal_month=month))
        await db.commit();print(f"created {concept['slug']} for {month}")

if __name__ == "__main__": asyncio.run(main(sys.argv[1] if len(sys.argv)>1 else date.today().strftime("%Y-%m")))
