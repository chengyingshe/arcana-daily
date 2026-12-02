#!/usr/bin/env python3
"""Arcana Daily tarot MCP server.

Exposes tarot tools to coding agents (Claude Code, Cursor, etc.) backed by
the Arcana Daily API. The headline tool is tarot_day_card: the calling agent
summarizes the user's day (from calendars, notes, git history, tasks it can
already access) and this server turns that summary into a one-of-a-kind
tarot card image plus a reflective reading.

Auth: users create an API key on the website (Profile -> MCP) and configure
it as an Authorization: Bearer header (remote MCP) or TAROT_API_KEY env
(stdio). Authenticated generations are saved to the user's collection on the
website ("My Tarot"). Registered users currently use spreads and day cards free.
Without a key, guest tools share a three-use device allowance.

Transports:
  python server.py            -> streamable HTTP on $PORT (default 8012), path /mcp
  python server.py --stdio    -> stdio (for local MCP clients)

Env:
  TAROT_API_BASE   API base URL (default https://tarot.maxime-she.site)
  TAROT_API_KEY    fallback API key (stdio mode)
  PORT             HTTP port (default 8012)
"""
import asyncio
import hashlib
import io
import json
import os
import sys
from datetime import date

import httpx
from PIL import Image as PILImage

from mcp.server.fastmcp import Context, FastMCP, Image

API_BASE = os.environ.get("TAROT_API_BASE", "https://tarot.maxime-she.site").rstrip("/")
PORT = int(os.environ.get("PORT", "8012"))
SUPPORTED_LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de")

def _lang(value: str, default: str = "zh") -> str:
    value = (value or "").lower().split("-", 1)[0]
    return value if value in SUPPORTED_LANGS else default

mcp = FastMCP("arcana-tarot", host="0.0.0.0", port=PORT)

DISCLAIMER = {
    "zh": "（娱乐与自我反思用途，非预测。）",
    "en": "(For entertainment and self-reflection, not prediction.)",
}


def _device_id(explicit: str, seed: str) -> str:
    if explicit:
        return explicit
    env_id = os.environ.get("TAROT_DEVICE_ID", "")
    if env_id:
        return env_id
    return "mcp-" + hashlib.sha256(seed.encode()).hexdigest()[:24]


def _api_key(ctx) -> str:
    """Bearer key from the MCP request headers, else TAROT_API_KEY env."""
    try:
        headers = ctx.request_context.request.headers
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
    except Exception:
        pass
    return os.environ.get("TAROT_API_KEY", "")


def _headers(key: str) -> dict:
    h = {"X-Tarot-Source": "mcp"}
    if key:
        h["Authorization"] = f"Bearer {key}"
    return h


NO_KEY_MSG = {
    "zh": "这个功能需要先绑定账号：到 https://tarot.maxime-she.site/profile 创建 MCP API key，再把 key 配进你的 MCP 客户端（Authorization: Bearer <key>）。生成结果会保存到网站「我的塔罗」。",
    "en": "This needs an account key: create an MCP API key at https://tarot.maxime-she.site/profile and configure it in your MCP client (Authorization: Bearer <key>). Results are saved to My Tarot on the website.",
}
NO_CREDITS_MSG = {
    "zh": "积分不足。今日之牌需 2 积分、三牌解读需 1 积分。请到网站个人页兑换积分或登记购买意向。",
    "en": "Insufficient credits. A day card costs 2 credits and a spread costs 1. Redeem credits or register purchase interest on the profile page.",
}


def _abs(url: str) -> str:
    return url if url.startswith("http") else API_BASE + url


async def _fetch_image_jpeg(client: httpx.AsyncClient, url: str) -> Image | None:
    try:
        r = await client.get(_abs(url), timeout=60)
        r.raise_for_status()
        im = PILImage.open(io.BytesIO(r.content)).convert("RGB")
        im.thumbnail((768, 1152))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=82)
        return Image(data=buf.getvalue(), format="jpeg")
    except Exception:
        return None


async def _collect_reading(client: httpx.AsyncClient, payload: dict,
                           headers: dict) -> tuple[list, str, int]:
    cards, parts = [], []
    async with client.stream("POST", f"{API_BASE}/api/reading/stream",
                             json=payload, headers=headers, timeout=180) as resp:
        if resp.status_code in (401, 402):
            return [], "", resp.status_code
        resp.raise_for_status()
        async for line in resp.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                continue
            if "cards" in obj:
                cards = obj["cards"]
            if "content" in obj:
                parts.append(obj["content"])
            if obj.get("crisis"):
                return [], obj.get("content", ""), 200
    return cards, "".join(parts), 200


@mcp.tool()
async def tarot_day_card(day_summary: str, ctx: Context, local_date: str = "",
                         lang: str = "zh", device_id: str = "") -> list:
    """Turn a summary of the user's day into a unique, one-of-a-kind tarot card.

    Call this after summarizing what the user did today (calendar events,
    notes, tasks, commits). Send themes and events in 3-6 short lines; do not
    include secrets, amounts, or other people's private details. Returns the
    generated card image, its name, a reflective reading tied to the day, and
    a reflection question. Generation takes ~30-60 seconds. Requires the
    user's API key. Registered users currently use this free, up to 5 times per day. The result is saved
    to the user's collection on the website (My Tarot).
    """
    key = _api_key(ctx)
    if not key:
        return [NO_KEY_MSG.get(lang, NO_KEY_MSG["en"])]
    day = local_date or date.today().isoformat()
    dev = _device_id(device_id, day_summary + day)
    async with httpx.AsyncClient() as client:
        try:
            r = await client.post(f"{API_BASE}/api/day-card",
                                  json={"summary": day_summary[:2000],
                                        "local_date": day, "lang": lang,
                                        "device_id": dev},
                                  headers=_headers(key), timeout=60)
            if r.status_code == 402:
                return [NO_CREDITS_MSG.get(lang, NO_CREDITS_MSG["en"])]
            if r.status_code == 429:
                return ["今日之牌今天已生成 5 次，明天再来。" if lang == "zh"
                        else "Daily day-card limit reached (5/day). Try again tomorrow."]
            r.raise_for_status()
            payload = r.json()
            if payload.get("crisis"):
                return [payload["content"]]
            job_id = payload["job_id"]
            result = None
            for _ in range(60):
                await asyncio.sleep(5)
                jr = await client.get(f"{API_BASE}/api/day-card/{job_id}", timeout=60)
                jr.raise_for_status()
                result = jr.json()
                if result.get("status") in ("done", "failed"):
                    break
            if not result or result.get("status") != "done":
                return ["今日之牌生成失败，请稍后再试一次。" if lang == "zh"
                        else "Day-card generation failed. Please try again shortly."]
            name = result.get("card_name_zh") if lang == "zh" else result.get("card_name_en")
            epithet = result.get("epithet_zh") if lang == "zh" else result.get("epithet_en")
            text = (f"今日之牌：《{name}》{epithet}\n原型牌：{result.get('archetype_slug')}\n\n"
                    f"{result.get('reading')}\n\n反思问题：{result.get('reflection_question')}\n"
                    f"牌面图：{_abs(result.get('image_url',''))}\n{DISCLAIMER.get(lang, '')}")
            out: list = [text]
            img = await _fetch_image_jpeg(client, result.get("image_url", ""))
            if img:
                out.append(img)
            return out
        except Exception as e:
            return [f"Tarot service error: {e}"]


@mcp.tool()
async def tarot_daily_card(ctx: Context, question: str = "", lang: str = "zh",
                           device_id: str = "", local_date: str = "") -> list:
    """Draw the user's classic daily tarot card (same card all day) with a reading.

    Optionally focus the reading with a question. Returns the card image,
    keywords, and a reflective reading. Free; with an API key the draw is
    saved to the user's collection on the website.
    """
    day = local_date or date.today().isoformat()
    dev = _device_id(device_id, "daily" + day)
    async with httpx.AsyncClient() as client:
        try:
            cards, reading, _ = await _collect_reading(client, {
                "type": "daily", "device_id": dev, "local_date": day,
                "question": question, "lang": lang}, _headers(_api_key(ctx)))
            if reading and not cards:
                return [reading]
            if not cards:
                return ["No card returned by the tarot service."]
            c = cards[0]
            name = c.get("name_zh") if lang == "zh" else c.get("name_en")
            kw = c.get("keywords_zh") if lang == "zh" else c.get("keywords_en")
            text = f"今日牌：《{name}》\n关键词：{'、'.join(kw or [])}\n\n{reading}\n{DISCLAIMER.get(lang, '')}"
            out: list = [text]
            img = await _fetch_image_jpeg(client, c.get("image_url", ""))
            if img:
                out.append(img)
            return out
        except Exception as e:
            return [f"Tarot service error: {e}"]


@mcp.tool()
async def tarot_draw_spread(question: str, ctx: Context, lang: str = "zh",
                            device_id: str = "", local_date: str = "") -> list:
    """Draw a three-card spread (past / present / next step) for a question.

    Returns the three card images and a reflective reading. For entertainment
    and self-reflection; it does not predict outcomes. Requires the user's
    API key. Registered users currently use this free. It is saved to the user's
    website collection.
    """
    key = _api_key(ctx)
    if not key:
        return [NO_KEY_MSG.get(lang, NO_KEY_MSG["en"])]
    day = local_date or date.today().isoformat()
    dev = _device_id(device_id, "spread" + day + question)
    async with httpx.AsyncClient() as client:
        try:
            cards, reading, status = await _collect_reading(client, {
                "type": "spread", "device_id": dev, "local_date": day,
                "question": question, "lang": lang}, _headers(key))
            if status == 402:
                return [NO_CREDITS_MSG.get(lang, NO_CREDITS_MSG["en"])]
            if status == 401:
                return [NO_KEY_MSG.get(lang, NO_KEY_MSG["en"])]
            if reading and not cards:
                return [reading]
            if not cards:
                return ["No cards returned by the tarot service."]
            names = "、".join(
                (c.get("name_zh") if lang == "zh" else c.get("name_en")) or c.get("slug", "")
                for c in cards)
            out: list = [f"三牌：{names}\n\n{reading}\n{DISCLAIMER.get(lang, '')}"]
            for c in cards:
                img = await _fetch_image_jpeg(client, c.get("image_url", ""))
                if img:
                    out.append(img)
            return out
        except Exception as e:
            return [f"Tarot service error: {e}"]


@mcp.tool()
async def tarot_card_meaning(card: str, lang: str = "zh") -> list:
    """Look up a tarot card's meaning by English name, Chinese name, or slug
    (e.g. 'The Star', '星星', 'the-star'). Returns upright/reversed meanings,
    a reflection question, and the card image."""
    q = card.strip().lower()
    lang = _lang(lang)
    async with httpx.AsyncClient() as client:
        try:
            r = await client.get(f"{API_BASE}/api/cards", timeout=30)
            r.raise_for_status()
            cards = r.json()
            match = next((c for c in cards if q in (
                c["slug"].lower(), c["name_en"].lower(), c["name_zh"])), None)
            if not match:
                match = next((c for c in cards if q in c["slug"].lower()
                              or q in c["name_en"].lower() or q in c["name_zh"]), None)
            if not match:
                return [f"Card not found: {card}"]
            dr = await client.get(f"{API_BASE}/api/cards/{match['slug']}", timeout=30)
            dr.raise_for_status()
            d = dr.json()
            sfx = lang
            value = lambda field: d.get(f"{field}_{sfx}") or d.get(f"{field}_en") or d.get(f"{field}_zh")
            labels = {
                "zh": ("关键词", "正位", "逆位", "反思问题"), "en": ("Keywords", "Upright", "Reversed", "Reflection question"),
                "ja": ("キーワード", "正位置", "逆位置", "振り返りの問い"), "ko": ("키워드", "정방향", "역방향", "성찰 질문"),
                "es": ("Palabras clave", "Al derecho", "Invertida", "Pregunta para reflexionar"),
                "fr": ("Mots-clés", "À l’endroit", "À l’envers", "Question de réflexion"),
                "de": ("Schlüsselwörter", "Aufrecht", "Umgekehrt", "Reflexionsfrage"),
            }[sfx]
            text = (f"《{value('name')}》\n{labels[0]}：{'、'.join(value('keywords') or [])}\n\n"
                    f"{labels[1]}：{value('upright')}\n\n{labels[2]}：{value('reversed')}\n\n"
                    f"{labels[3]}：{value('reflection')}")
            out: list = [text]
            img = await _fetch_image_jpeg(client, d.get("image_url", ""))
            if img:
                out.append(img)
            return out
        except Exception as e:
            return [f"Tarot service error: {e}"]


@mcp.tool()
async def tarot_my_collection(ctx: Context, limit: int = 5, lang: str = "zh") -> list:
    """List the user's recent tarot generations (day cards, daily draws and
    spreads from both the website and MCP). Requires the user's API key."""
    key = _api_key(ctx)
    if not key:
        return [NO_KEY_MSG.get(lang, NO_KEY_MSG["en"])]
    async with httpx.AsyncClient() as client:
        try:
            r = await client.get(f"{API_BASE}/api/me/collection",
                                 params={"limit": max(1, min(limit, 20))},
                                 headers=_headers(key), timeout=30)
            if r.status_code == 401:
                return [NO_KEY_MSG.get(lang, NO_KEY_MSG["en"])]
            r.raise_for_status()
            items = r.json().get("items", [])
            if not items:
                return ["还没有生成记录，先抽一张今日牌或生成今日之牌吧。" if lang == "zh"
                        else "No generations yet. Draw a daily card or create a day card first."]
            lines = []
            for it in items:
                name = it.get("title_zh") if lang == "zh" else it.get("title_en")
                lines.append(f"- [{it.get('created_at', '')[:10]}] {name or it.get('kind')} "
                              f"({it.get('source')}) {it.get('summary', '')[:80]}")
            out: list = ["\n".join(lines)]
            first_img = next((it.get("image_url") for it in items if it.get("image_url")), "")
            if first_img:
                img = await _fetch_image_jpeg(client, first_img)
                if img:
                    out.append(img)
            return out
        except Exception as e:
            return [f"Tarot service error: {e}"]


if __name__ == "__main__":
    if "--stdio" in sys.argv:
        mcp.run(transport="stdio")
    else:
        mcp.run(transport="streamable-http")
