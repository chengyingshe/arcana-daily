"""MCP presentation tests: fake API transport, real registered tool calls."""
import importlib.util
import re
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

SPEC = importlib.util.spec_from_file_location(
    "tarot_mcp_localization", Path(__file__).resolve().parents[1] / "tarot-mcp" / "server.py"
)
server = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(server)
LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de")
TITLES = {
    "zh": ("今日之牌", "今日牌", "三牌", "我的收藏"),
    "en": ("Day card", "Daily card", "Three-card spread", "My collection"),
    "ja": ("今日のオリジナルカード", "今日のカード", "3枚のスプレッド", "マイコレクション"),
    "ko": ("오늘의 맞춤 카드", "오늘의 카드", "세 장 스프레드", "내 컬렉션"),
    "es": ("Carta personalizada del día", "Carta del día", "Tirada de tres cartas", "Mi colección"),
    "fr": ("Carte personnalisée du jour", "Carte du jour", "Tirage à trois cartes", "Ma collection"),
    "de": ("Persönliche Tageskarte", "Tageskarte", "Drei-Karten-Legung", "Meine Sammlung"),
}


@pytest.fixture
def api(monkeypatch):
    card = {"slug": "the-star", "image_url": "/star.webp", "name_zh": "星星"}
    for lang in LANGS:
        card.update({f"name_{lang}": f"Star-{lang}", f"keywords_{lang}": [f"Hope-{lang}", "Calm"],
                     f"upright_{lang}": f"Upright-{lang}", f"reversed_{lang}": f"Reversed-{lang}",
                     f"reflection_{lang}": f"Reflect-{lang}"})
    state = {"card": card, "requests": [], "crisis": False, "empty": False}

    def handle(request):
        state["requests"].append(request)
        path = request.url.path
        if path == "/api/day-card":
            body = {"crisis": True, "content": "Support only"} if state["crisis"] else {"job_id": "job"}
        elif path == "/api/day-card/job":
            body = {"status": "done", "archetype_slug": "the-star", "reading": "Reading",
                    "reflection_question": "Reflect?", "image_url": "/star.webp"}
            for lang in LANGS:
                body.update({f"card_name_{lang}": f"Star-{lang}", f"epithet_{lang}": f"Calm-{lang}"})
        elif path == "/api/cards":
            body = [card]
        elif path == "/api/cards/the-star":
            body = card
        elif path == "/api/me/collection":
            item = {"created_at": "2026-01-02", "source": "mcp", "summary": "Summary", "image_url": "/star.webp"}
            item.update({f"title_{lang}": f"Star-{lang}" for lang in LANGS})
            body = {"items": [] if state["empty"] else [item]}
        elif path == "/api/reading/stream":
            import json
            payload = {"crisis": True, "content": "Support only"} if state["crisis"] else {
                "cards": [card], "content": "Reading"}
            return httpx.Response(200, text="data: " + json.dumps(payload) + "\n\ndata: [DONE]\n\n")
        else:
            raise AssertionError(path)
        return httpx.Response(200, json=body)

    client = httpx.AsyncClient
    monkeypatch.setattr(server.httpx, "AsyncClient", lambda: client(transport=httpx.MockTransport(handle)))
    monkeypatch.setattr(server, "_api_key", lambda ctx: "test-key")
    monkeypatch.setattr(server.asyncio, "sleep", AsyncMock())
    state["image"] = server.Image(data=b"unchanged-image", format="jpeg")
    state["fetch"] = AsyncMock(return_value=state["image"])
    monkeypatch.setattr(server, "_fetch_image_jpeg", state["fetch"])
    return state


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("tool,title_index", [
    ("tarot_day_card", 0), ("tarot_daily_card", 1), ("tarot_draw_spread", 2),
    ("tarot_card_meaning", None), ("tarot_my_collection", 3),
])
async def test_five_tools_localized(lang, tool, title_index, api):
    kwargs = {"lang": lang}
    if tool == "tarot_day_card":
        kwargs["day_summary"] = "An ordinary day"
    elif tool == "tarot_draw_spread":
        kwargs["question"] = "What can I reflect on?"
    elif tool == "tarot_card_meaning":
        kwargs["card"] = "the-star"
    # FastMCP injects Context, exercising the actual registered tool path.
    result = await server.mcp._tool_manager.call_tool(tool, kwargs)
    text = result[0]
    assert f"Star-{lang}" in text
    if title_index is not None:
        assert text.startswith(TITLES[lang][title_index])
    if tool in ("tarot_daily_card", "tarot_card_meaning"):
        assert server.LABELS[lang]["keywords"] + server.LABELS[lang]["colon"] in text
        assert f"Hope-{lang}" + server.LABELS[lang]["separator"] + "Calm" in text
    if tool == "tarot_card_meaning":
        for label in ("upright", "reversed", "reflection"):
            assert server.LABELS[lang][label] + server.LABELS[lang]["colon"] in text
    if tool == "tarot_day_card":
        for label in ("archetype", "reflection", "image"):
            assert server.LABELS[lang][label] + server.LABELS[lang]["colon"] in text
    if lang == "en":
        assert not re.search(r"[㐀-鿿《》：、]", text)
    assert result[1] is api["image"]
    assert api["fetch"].await_args.args[1] == "/star.webp"


def test_translation_keys_complete():
    assert set(server.LABELS) == set(LANGS)
    assert all(set(labels) == set(server.LABELS["en"]) for labels in server.LABELS.values())
    assert all(value for labels in server.LABELS.values() for value in labels.values())


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", LANGS)
async def test_empty_collection_localized(lang, api):
    api["empty"] = True
    assert await server.tarot_my_collection(None, lang=lang) == [server.LABELS[lang]["empty_collection"]]
    api["fetch"].assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("tool", ["tarot_day_card", "tarot_daily_card", "tarot_draw_spread"])
async def test_crisis_passthrough_without_labels_or_images(lang, tool, api):
    api["crisis"] = True
    kwargs = {"lang": lang, "ctx": None}
    if tool == "tarot_day_card":
        kwargs["day_summary"] = "Summary"
    elif tool == "tarot_draw_spread":
        kwargs["question"] = "Question"
    assert await getattr(server, tool)(**kwargs) == ["Support only"]
    api["fetch"].assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("lang,expected", [("en-US", "en"), ("zh-TW", "zh"), ("ja-JP", "ja"), ("unknown", "zh")])
async def test_presentation_normalization_preserves_existing_fallback(lang, expected, api):
    result = await server.tarot_daily_card(None, lang=lang)
    assert result[0].startswith(TITLES[expected][1])


def test_localized_content_fallback():
    assert server._value({"name_en": "Star", "name_zh": "星星"}, "name", "ko") == "Star"
    assert server._value({"name_zh": "星星"}, "name", "ko") == "星星"
