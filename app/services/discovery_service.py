from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
import httpx
from PIL import Image
from sqlalchemy import select
from app.config import settings
from app.database import async_session_factory
from app.models import DailyDiscoveryCounter, DiscoveredCard, LedgerEntry, User
from app.services.ledger_service import append_entry
from app.services.v28_service import shanghai_today

log = logging.getLogger(__name__)
DATA = Path(__import__("os").getenv("DATA_DIR", "/data")); (DATA / "discovered").mkdir(parents=True, exist_ok=True)
BASE = settings.SUB2API_BASE_URL.rstrip("/")
LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de")
STYLE = "Modern flat illustration, deep navy night, subtle stars, elegant gold line accents, thin gold tarot border, vertical composition, no text, letters, numbers or watermark"


def _headers():
    if not settings.SUB2API_KEY:
        raise RuntimeError("SUB2API_KEY is not configured")
    return {"Authorization": f"Bearer {settings.SUB2API_KEY}", "Content-Type": "application/json"}


def _json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    return json.loads(text[text.find("{"):text.rfind("}") + 1])


async def reserve_slot(db) -> bool:
    day = shanghai_today()
    row = (await db.execute(select(DailyDiscoveryCounter).where(
        DailyDiscoveryCounter.local_date == day).with_for_update())).scalar_one_or_none()
    if row is None:
        row = DailyDiscoveryCounter(local_date=day, reserved=0, completed=0); db.add(row); await db.flush()
    if row.reserved >= settings.DISCOVERY_DAILY_LIMIT:
        return False
    row.reserved += 1
    return True


async def release_slot(db, completed=False):
    row = (await db.execute(select(DailyDiscoveryCounter).where(
        DailyDiscoveryCounter.local_date == shanghai_today()).with_for_update())).scalar_one()
    if completed:
        row.completed += 1
    else:
        row.reserved = max(0, row.reserved - 1)


async def _concept(rarity: str, existing: list[str]) -> dict:
    schema = "For each of zh,en,ja,ko,es,fr,de provide name_LANG, keywords_LANG (3-4), upright_LANG, reversed_LANG. Also provide slug, card_type, themes (1-3 from career,money,love,family,health,study,relationships,growth,travel,choice,calm,celebration), image_prompt."
    prompt = f"Invent one original reflective tarot card. Rarity: {rarity}; if legendary make it archetypal. {schema} Existing names/slugs forbidden: {existing[-250:]}. No real people, political figures, sacred religious depictions, prediction, fate claims, medical/legal/financial advice, death claims. JSON only."
    async with httpx.AsyncClient(timeout=180) as client:
        r = await client.post(f"{BASE}/chat/completions", headers=_headers(), json={"model":"gpt-5.6-sol","messages":[{"role":"system","content":"You create safe original tarot metaphors for entertainment and self-reflection."},{"role":"user","content":prompt}],"response_format":{"type":"json_object"},"stream":False})
        r.raise_for_status(); return _json(r.json()["choices"][0]["message"]["content"])


async def _image(prompt: str, slug: str) -> str:
    payload = {"model":"gpt-image-2","prompt":f"{prompt}. {STYLE}","size":"1024x1536","response_format":"b64_json"}
    async with httpx.AsyncClient(timeout=300) as client:
        r = await client.post(f"{BASE}/images/generations", headers=_headers(), json=payload); r.raise_for_status(); item=r.json()["data"][0]
        if item.get("b64_json"): raw=base64.b64decode(item["b64_json"])
        else:
            q=await client.get(item["url"]);q.raise_for_status();raw=q.content
    with Image.open(io.BytesIO(raw)) as im:
        im=im.convert("RGB");im=im.resize((768,round(im.height*768/im.width)),Image.Resampling.LANCZOS)
        out=DATA/"discovered"/f"{slug}.webp";im.save(out,"WEBP",quality=92,method=6)
    return f"/assets/discovered/{slug}.webp"


def _valid(obj: dict) -> bool:
    required=["slug","card_type","themes","image_prompt"]+[f"{k}_{lang}" for lang in LANGS for k in ("name","keywords","upright","reversed")]
    return all(obj.get(k) for k in required) and bool(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*",obj["slug"]))


async def run_discovery_job(user_id, rarity: str, trigger_kind: str, question_hash: str | None):
    async with async_session_factory() as db:
        try:
            existing=list((await db.execute(select(DiscoveredCard.slug))).scalars())
            # Include base names/slugs without importing API globals.
            base=json.loads((Path(__file__).parents[2]/"data/cards.json").read_text())
            forbidden=existing+[c["slug"] for c in base]+[c["name_en"] for c in base]
            obj=None
            for _ in range(2):
                obj=await _concept(rarity,forbidden)
                collision=obj.get("slug") in forbidden or obj.get("name_en") in forbidden
                if _valid(obj) and not collision:break
                obj=None
            if not obj:raise ValueError("discovery uniqueness validation failed")
            image=None
            for attempt in range(2):
                try:image=await _image(obj["image_prompt"],obj["slug"]);break
                except Exception:
                    if attempt:raise
            card=DiscoveredCard(slug=obj["slug"],data=obj,rarity=rarity,card_type=obj["card_type"],discoverer_id=user_id,image_path=image,status="active")
            db.add(card);await db.flush()
            ledger=await append_entry(db,user_id=user_id,device_id=None,entry_date=shanghai_today(),kind="discovery",card_slug=obj["slug"],reversed=False,genesis=True,payload={"card_slug":obj["slug"],"rarity":rarity,"trigger_kind":trigger_kind,"question_hash":question_hash})
            card.serial=ledger.id
            await release_slot(db,completed=True);await db.commit()
        except Exception:
            log.exception("discovery job failed")
            try:await release_slot(db,completed=False);await db.commit()
            except Exception:await db.rollback()
