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
website ("My Tarot"). Free members have 1 day card and 3 spreads per day;
Pro members have 5 generations per day of each.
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

# MCP presentation strings are independent of the web application's translations.
LABELS = {
    "zh": {
        "day": "今日之牌", "daily": "今日牌", "spread": "三牌", "collection": "我的收藏",
        "keywords": "关键词", "upright": "正位", "reversed": "逆位",
        "reflection": "反思问题", "archetype": "原型牌", "image": "牌面图",
        "colon": "：", "separator": "、", "name": "《{name}》",
        "empty_collection": "还没有生成记录，先抽一张今日牌或生成今日之牌吧。",
        "disclaimer": "（娱乐与自我反思用途，非预测。）",
    },
    "en": {
        "day": "Day card", "daily": "Daily card", "spread": "Three-card spread", "collection": "My collection",
        "keywords": "Keywords", "upright": "Upright", "reversed": "Reversed",
        "reflection": "Reflection question", "archetype": "Archetype", "image": "Card image",
        "colon": ": ", "separator": ", ", "name": "{name}",
        "empty_collection": "No generations yet. Draw a daily card or create a day card first.",
        "disclaimer": "(For entertainment and self-reflection, not prediction.)",
    },
    "ja": {
        "day": "今日のオリジナルカード", "daily": "今日のカード", "spread": "3枚のスプレッド", "collection": "マイコレクション",
        "keywords": "キーワード", "upright": "正位置", "reversed": "逆位置",
        "reflection": "振り返りの問い", "archetype": "原型カード", "image": "カード画像",
        "colon": "：", "separator": "、", "name": "「{name}」",
        "empty_collection": "まだ記録がありません。今日のカードを引くか、オリジナルカードを作成してください。",
        "disclaimer": "（娯楽と自己省察のためのものであり、予測ではありません。）",
    },
    "ko": {
        "day": "오늘의 맞춤 카드", "daily": "오늘의 카드", "spread": "세 장 스프레드", "collection": "내 컬렉션",
        "keywords": "키워드", "upright": "정방향", "reversed": "역방향",
        "reflection": "성찰 질문", "archetype": "원형 카드", "image": "카드 이미지",
        "colon": ": ", "separator": ", ", "name": "{name}",
        "empty_collection": "아직 기록이 없습니다. 오늘의 카드를 뽑거나 맞춤 카드를 만들어 보세요.",
        "disclaimer": "(오락과 자기 성찰을 위한 것이며 예측이 아닙니다.)",
    },
    "es": {
        "day": "Carta personalizada del día", "daily": "Carta del día", "spread": "Tirada de tres cartas", "collection": "Mi colección",
        "keywords": "Palabras clave", "upright": "Al derecho", "reversed": "Invertida",
        "reflection": "Pregunta para reflexionar", "archetype": "Arquetipo", "image": "Imagen de la carta",
        "colon": ": ", "separator": ", ", "name": "{name}",
        "empty_collection": "Aún no hay registros. Saca una carta del día o crea una carta personalizada primero.",
        "disclaimer": "(Para entretenimiento y autorreflexión, no para predicciones.)",
    },
    "fr": {
        "day": "Carte personnalisée du jour", "daily": "Carte du jour", "spread": "Tirage à trois cartes", "collection": "Ma collection",
        "keywords": "Mots-clés", "upright": "À l’endroit", "reversed": "À l’envers",
        "reflection": "Question de réflexion", "archetype": "Archétype", "image": "Image de la carte",
        "colon": " : ", "separator": ", ", "name": "« {name} »",
        "empty_collection": "Aucune création pour le moment. Tirez une carte du jour ou créez une carte personnalisée.",
        "disclaimer": "(Pour le divertissement et la réflexion personnelle, pas pour la prédiction.)",
    },
    "de": {
        "day": "Persönliche Tageskarte", "daily": "Tageskarte", "spread": "Drei-Karten-Legung", "collection": "Meine Sammlung",
        "keywords": "Schlüsselwörter", "upright": "Aufrecht", "reversed": "Umgekehrt",
        "reflection": "Reflexionsfrage", "archetype": "Archetyp", "image": "Kartenbild",
        "colon": ": ", "separator": ", ", "name": "„{name}“",
        "empty_collection": "Noch keine Einträge. Ziehe zuerst eine Tageskarte oder erstelle eine persönliche Tageskarte.",
        "disclaimer": "(Zur Unterhaltung und Selbstreflexion, nicht zur Vorhersage.)",
    },
}
DISCLAIMER = {lang: labels["disclaimer"] for lang, labels in LABELS.items()}
LIMIT_MESSAGES = {
    "zh": "今日免费额度已用完，请于重置后再试或升级 Pro。",
    "en": "Today's free allowance is exhausted. Try after reset or upgrade to Pro.",
    "ja": "本日の無料枠を使い切りました。リセット後に再試行するかProにアップグレードしてください。",
    "ko": "오늘의 무료 횟수를 모두 사용했습니다. 초기화 후 다시 시도하거나 Pro로 업그레이드하세요.",
    "es": "Has agotado el cupo gratuito de hoy. Espera al reinicio o mejora a Pro.",
    "fr": "Le quota gratuit du jour est épuisé. Attendez la réinitialisation ou passez à Pro.",
    "de": "Das heutige kostenlose Kontingent ist aufgebraucht. Warte bis zur Zurücksetzung oder wechsle zu Pro.",
}
PRO_LIMIT_STATUS = 460  # Internal reading collector result; not an HTTP response.
PRO_LIMIT_MESSAGES = {
    "zh": "今天此项 Pro 反思次数已用完，明日重置（北京时间）。",
    "en": "Today’s Pro limit for this reflection is reached. It resets tomorrow (Shanghai time).",
    "ja": "本日のPro上限に達しました。明日（上海時間）リセットされます。",
    "ko": "오늘 Pro 한도에 도달했습니다. 내일(상하이 시간) 초기화됩니다.",
    "es": "Has alcanzado el límite Pro de hoy. Se reinicia mañana (hora de Shanghái).",
    "fr": "La limite Pro du jour est atteinte. Elle se réinitialise demain (heure de Shanghai).",
    "de": "Das heutige Pro-Limit ist erreicht. Es wird morgen (Shanghai-Zeit) zurückgesetzt.",
}



def _value(data: dict, field: str, lang: str):
    """Prefer localized API content, preserving the existing English/Chinese fallback."""
    return data.get(f"{field}_{lang}") or data.get(f"{field}_en") or data.get(f"{field}_zh")


def _label(lang: str, key: str, value: str) -> str:
    labels = LABELS[lang]
    return labels[key] + labels["colon"] + value


def _name(value: str, lang: str) -> str:
    return LABELS[lang]["name"].format(name=value)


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
        if resp.status_code in (401, 402, 429):
            body = await resp.aread()
            try:
                if json.loads(body).get("code") == "free_limit_reached":
                    return [], "", PRO_LIMIT_STATUS if json.loads(body).get("upgrade") is False else 429
            except (ValueError, AttributeError):
                pass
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
    user's API key. Free members have 1 per day (Asia/Shanghai); Pro members have 5 per day. The result is saved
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
                if r.json().get("code") == "free_limit_reached":
                    return [(PRO_LIMIT_MESSAGES if r.json().get("upgrade") is False else LIMIT_MESSAGES)[_lang(lang)]]
                return [NO_CREDITS_MSG.get(lang, NO_CREDITS_MSG["en"])]
            if r.status_code == 429:
                return [LIMIT_MESSAGES[_lang(lang)]]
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
            lang = _lang(lang)
            name = _name(_value(result, "card_name", lang), lang)
            epithet = _value(result, "epithet", lang) or ""
            text = (_label(lang, "day", f"{name} {epithet}".rstrip()) + "\n"
                    + _label(lang, "archetype", str(result.get("archetype_slug"))) + "\n\n"
                    + str(result.get("reading")) + "\n\n"
                    + _label(lang, "reflection", str(result.get("reflection_question"))) + "\n"
                    + _label(lang, "image", _abs(result.get("image_url", ""))) + "\n"
                    + DISCLAIMER[lang])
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
            lang = _lang(lang)
            name = _name(_value(c, "name", lang), lang)
            kw = LABELS[lang]["separator"].join(_value(c, "keywords", lang) or [])
            text = (_label(lang, "daily", name) + "\n" + _label(lang, "keywords", kw)
                    + f"\n\n{reading}\n{DISCLAIMER[lang]}")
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
    API key. Free members have 3 spreads per day (Asia/Shanghai); Pro members have 5 per day. It is saved to the user's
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
            if status == PRO_LIMIT_STATUS:
                return [PRO_LIMIT_MESSAGES[_lang(lang)]]
            if status == 429:
                return [LIMIT_MESSAGES[_lang(lang)]]
            if status == 401:
                return [NO_KEY_MSG.get(lang, NO_KEY_MSG["en"])]
            if reading and not cards:
                return [reading]
            if not cards:
                return ["No cards returned by the tarot service."]
            lang = _lang(lang)
            names = LABELS[lang]["separator"].join(
                _value(c, "name", lang) or c.get("slug", "") for c in cards)
            out: list = [_label(lang, "spread", names) + f"\n\n{reading}\n{DISCLAIMER[lang]}"]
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
            value = lambda field: _value(d, field, lang)
            keywords = LABELS[lang]["separator"].join(value("keywords") or [])
            text = (_name(value("name"), lang) + "\n" + _label(lang, "keywords", keywords)
                    + "\n\n" + _label(lang, "upright", str(value("upright")))
                    + "\n\n" + _label(lang, "reversed", str(value("reversed")))
                    + "\n\n" + _label(lang, "reflection", str(value("reflection"))))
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
            lang = _lang(lang)
            if not items:
                return [LABELS[lang]["empty_collection"]]
            lines = [LABELS[lang]["collection"]]
            for it in items:
                name = _value(it, "title", lang)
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
