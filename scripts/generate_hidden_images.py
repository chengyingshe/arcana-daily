#!/usr/bin/env python3
"""Generate missing preset hidden-card artwork in the persistent data volume."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

import httpx
from PIL import Image

ROOT = Path(__file__).parents[1]
DATA = Path(os.getenv("DATA_DIR", "/data"))
OUT = DATA / "hidden"
BASE = os.getenv("SUB2API_BASE_URL", os.getenv("SUB2API_BASE", "https://sub2api.chengying-she.top/v1")).rstrip("/")
KEY = os.getenv("SUB2API_KEY", "")
STYLE = "Modern flat illustration, deep navy night, subtle stars, elegant gold line accents, thin gold tarot border, vertical composition, no text, letters, numbers or watermark"


async def generate(client: httpx.AsyncClient, card: dict) -> None:
    target = OUT / f"{card['slug']}.webp"
    if target.exists() and target.stat().st_size:
        print(f"exists {card['slug']} {target.stat().st_size}")
        return
    payload = {
        "model": "gpt-image-2",
        "prompt": f"{card['image_prompt']}. {STYLE}",
        "size": "1024x1536",
        "response_format": "b64_json",
    }
    error = None
    for attempt in range(1, 4):
        try:
            response = await client.post(
                f"{BASE}/images/generations",
                headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"},
                json=payload,
            )
            response.raise_for_status()
            item = response.json()["data"][0]
            if item.get("b64_json"):
                raw = base64.b64decode(item["b64_json"])
            else:
                download = await client.get(item["url"])
                download.raise_for_status()
                raw = download.content
            with Image.open(io.BytesIO(raw)) as image:
                image = image.convert("RGB")
                image = image.resize((768, round(image.height * 768 / image.width)), Image.Resampling.LANCZOS)
                image.save(target, "WEBP", quality=92, method=6)
            print(f"generated {card['slug']} {target.stat().st_size}")
            return
        except Exception as exc:  # report every retry without exposing credentials
            error = exc
            print(f"retry {attempt}/3 {card['slug']}: {type(exc).__name__}: {exc}")
    raise RuntimeError(f"failed {card['slug']} after 3 attempts: {error}")


async def main() -> None:
    if not KEY:
        raise RuntimeError("SUB2API_KEY is not configured")
    OUT.mkdir(parents=True, exist_ok=True)
    cards = json.loads((ROOT / "data/hidden_cards.json").read_text())
    failures = []
    async with httpx.AsyncClient(timeout=300) as client:
        for card in cards:
            try:
                await generate(client, card)
            except Exception as exc:
                failures.append((card["slug"], str(exc)))
    if failures:
        for slug, error in failures:
            print(f"FAILED {slug}: {error}")
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
