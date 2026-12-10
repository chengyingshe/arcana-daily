from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from typing import Iterable
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import LedgerEntry, MerkleRoot

from app.services.draw_engine import FREE_ODDS_TABLE

ZERO_HASH = "0" * 64
LOCK_ID = 0x5441524F54


def canonical_json(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def entry_digest(prev_hash: str, payload: dict, created_at: datetime) -> str:
    stamp = created_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return hashlib.sha256((prev_hash + canonical_json(payload) + stamp).encode()).hexdigest()


async def find_daily_entry(db: AsyncSession, *, user_id, device_id, entry_date, kind="daily"):
    identity = LedgerEntry.user_id == user_id if user_id else (
        LedgerEntry.device_hash == hashlib.sha256((device_id or "").encode()).hexdigest()
    )
    return (await db.execute(select(LedgerEntry).where(
        identity, LedgerEntry.entry_date == entry_date, LedgerEntry.kind == kind,
    ).order_by(LedgerEntry.id).limit(1))).scalar_one_or_none()


async def append_entry(db: AsyncSession, *, user_id, device_id: str | None, entry_date: date,
                       kind: str, card_slug: str, reversed: bool, payload: dict,
                       sequence: int | None = None, genesis: bool = False,
                       daily_idempotent: bool = False) -> LedgerEntry:
    # One transaction-scoped PostgreSQL advisory lock serializes the global chain tail and daily lookup.
    await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": LOCK_ID})
    if daily_idempotent:
        existing = await find_daily_entry(db, user_id=user_id, device_id=device_id,
                                          entry_date=entry_date, kind=kind)
        if existing:
            return existing
    prev = ZERO_HASH if genesis else (await db.execute(
        select(LedgerEntry.entry_hash).order_by(LedgerEntry.id.desc()).limit(1)
    )).scalar_one_or_none() or ZERO_HASH
    now = datetime.now(timezone.utc)
    device_hash = hashlib.sha256(device_id.encode()).hexdigest() if device_id else None
    snapshot = dict(payload)
    snapshot.setdefault("card_slug", card_slug)
    snapshot.setdefault("reversed", reversed)
    snapshot.setdefault("generated_at", now.isoformat().replace("+00:00", "Z"))
    if sequence is not None:
        snapshot.setdefault("sequence", sequence)
    row = LedgerEntry(user_id=user_id, device_hash=device_hash, entry_date=entry_date,
                      kind=kind, card_slug=card_slug, reversed=reversed, sequence=sequence,
                      payload_json=snapshot, prev_hash=prev,
                      entry_hash=entry_digest(prev, snapshot, now), created_at=now)
    db.add(row)
    await db.flush()
    return row


def merkle_layers(hashes: Iterable[str]) -> list[list[str]]:
    layer = list(hashes)
    if not layer:
        return [[ZERO_HASH]]
    layers = [layer]
    while len(layer) > 1:
        if len(layer) % 2:
            layer = layer + [layer[-1]]
        layer = [hashlib.sha256(bytes.fromhex(layer[i]) + bytes.fromhex(layer[i + 1])).hexdigest()
                 for i in range(0, len(layer), 2)]
        layers.append(layer)
    return layers


def merkle_proof(hashes: list[str], index: int) -> list[dict]:
    proof = []
    layer = list(hashes)
    idx = index
    while len(layer) > 1:
        if len(layer) % 2:
            layer.append(layer[-1])
        sibling = idx ^ 1
        proof.append({"hash": layer[sibling], "position": "left" if sibling < idx else "right"})
        layer = [hashlib.sha256(bytes.fromhex(layer[i]) + bytes.fromhex(layer[i + 1])).hexdigest()
                 for i in range(0, len(layer), 2)]
        idx //= 2
    return proof


def verify_proof(leaf: str, proof: list[dict], root: str) -> bool:
    value = leaf
    for step in proof:
        if step["position"] == "left":
            value = hashlib.sha256(bytes.fromhex(step["hash"]) + bytes.fromhex(value)).hexdigest()
        else:
            value = hashlib.sha256(bytes.fromhex(value) + bytes.fromhex(step["hash"])).hexdigest()
    return value == root


async def compute_merkle_root(db: AsyncSession, day: date) -> MerkleRoot:
    hashes = list((await db.execute(select(LedgerEntry.entry_hash).where(
        LedgerEntry.entry_date == day).order_by(LedgerEntry.id))).scalars())
    root = merkle_layers(hashes)[-1][0]
    row = await db.get(MerkleRoot, day)
    if row:
        row.root, row.count, row.computed_at = root, len(hashes), datetime.now(timezone.utc)
    else:
        row = MerkleRoot(date=day, root=root, count=len(hashes))
        db.add(row)
    await db.flush()
    return row


async def verify_entry(db: AsyncSession, serial: int) -> dict | None:
    row = await db.get(LedgerEntry, serial)
    if not row:
        return None
    recalculated = entry_digest(row.prev_hash, row.payload_json, row.created_at)
    previous = None
    if row.prev_hash != ZERO_HASH:
        previous = (await db.execute(select(LedgerEntry).where(
            LedgerEntry.id < row.id).order_by(LedgerEntry.id.desc()).limit(1))).scalar_one_or_none()
    prev_ok = row.prev_hash == ZERO_HASH or bool(previous and previous.entry_hash == row.prev_hash)
    rows = list((await db.execute(select(LedgerEntry).where(
        LedgerEntry.entry_date == row.entry_date).order_by(LedgerEntry.id))).scalars())
    hashes = [x.entry_hash for x in rows]
    proof = merkle_proof(hashes, next(i for i, x in enumerate(rows) if x.id == row.id))
    root_row = await db.get(MerkleRoot, row.entry_date)
    root = root_row.root if root_row else merkle_layers(hashes)[-1][0]
    merkle_ok = verify_proof(row.entry_hash, proof, root)
    return {"serial": row.id, "entry_date": row.entry_date.isoformat(), "kind": row.kind,
            "card_slug": row.card_slug, "reversed": row.reversed, "sequence": row.sequence,
            "odds_table": row.payload_json.get("odds_table", FREE_ODDS_TABLE),
            "entry_hash": row.entry_hash, "prev_hash": row.prev_hash, "payload": row.payload_json,
            "created_at": row.created_at.isoformat(), "chain_valid": recalculated == row.entry_hash and prev_ok,
            "entry_hash_valid": recalculated == row.entry_hash, "prev_hash_valid": prev_ok,
            "merkle_proof": proof, "merkle_root": root, "merkle_valid": merkle_ok,
            "anchored": bool(root_row and root_row.anchor_ref)}
