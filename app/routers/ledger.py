from __future__ import annotations

from datetime import date
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.models import MerkleRoot
from app.services.ledger_service import verify_entry

router = APIRouter(prefix="/api/ledger", tags=["ledger"])


@router.get("/verify/{serial}")
async def verify(serial: int, db: Annotated[AsyncSession, Depends(get_db)]):
    result = await verify_entry(db, serial)
    if not result:
        raise HTTPException(404, "ledger entry not found")
    return result


@router.get("/root/{day}")
async def root(day: date, db: Annotated[AsyncSession, Depends(get_db)]):
    row = await db.get(MerkleRoot, day)
    if not row:
        raise HTTPException(404, "root not computed")
    return {"date": row.date, "root": row.root, "count": row.count,
            "computed_at": row.computed_at, "anchor_type": row.anchor_type,
            "anchor_ref": row.anchor_ref, "anchored_at": row.anchored_at}
