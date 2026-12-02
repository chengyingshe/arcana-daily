#!/usr/bin/env python3
"""Offline allowance recovery. Stop ALL API workers before running this script.

Run inside a one-off compose container after stopping the tarot service:
  docker compose stop tarot
  docker compose run --rm --no-deps -e PYTHONPATH=/app tarot python scripts/recover-interrupted-generations.py --workers-stopped
  docker compose up -d tarot
Never use during a rolling deploy. Does not mutate the audit ledger.
"""
import argparse
import asyncio
from app.database import Base, engine, async_session_factory
from app.services.billing_service import recover_interrupted_generations

async def main():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_session_factory() as db:
        result = await recover_interrupted_generations(db)
        await db.commit()
        print(result)
    await engine.dispose()

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workers-stopped', required=True, action='store_true')
    parser.parse_args()
    asyncio.run(main())
