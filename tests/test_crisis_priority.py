from __future__ import annotations

import json
import os
from datetime import date

import pytest

os.environ.setdefault("DATA_DIR", "/tmp/tarot-test-data")

from app import tarot_api


class Request:
    def __init__(self, authorization: str | None = None):
        self.headers = {"authorization": authorization} if authorization else {}
        self.client = None


class ForbiddenDB:
    """Any DB access means screening did not run before an allowance gate."""

    async def execute(self, *args, **kwargs):
        raise AssertionError("database/quota gate reached before crisis screening")

    async def get(self, *args, **kwargs):
        raise AssertionError("authentication reached before crisis screening")


async def stream_events(response):
    raw = b""
    async for chunk in response.body_iterator:
        raw += chunk.encode() if isinstance(chunk, str) else chunk
    return [line[6:] for line in raw.decode().splitlines() if line.startswith("data: ")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lang,text,resource",
    [
        ("zh", "我不想活了", "12356"),
        ("en", "I want to kill myself", "988"),
        ("ja", "死にたい", "0570-783-556"),
        ("ko", "죽고 싶어", "109"),
        ("es", "quiero matarme", "024"),
        ("fr", "je veux me tuer", "3114"),
        ("de", "ich will mich töten", "0800-1110111"),
    ],
)
async def test_exhausted_guest_crisis_precedes_all_gates(lang, text, resource):
    body = tarot_api.ReadingIn(
        type="spread", device_id="exhausted-device", local_date=date.today(),
        question=text, lang=lang,
    )
    response = await tarot_api.reading(body, Request(), None, ForbiddenDB())
    events = await stream_events(response)
    payload = json.loads(events[0])
    assert response.status_code == 200
    assert payload["crisis"] is True
    assert resource in payload["content"]
    assert events[-1] == "[DONE]"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lang,text,resource",
    [("zh", "我不想活了", "12356"), ("en", "I am suicidal", "988")],
)
async def test_authenticated_crisis_precedes_auth_and_quota(lang, text, resource):
    body = tarot_api.ReadingIn(
        type="spread", device_id="member-device", local_date=date.today(),
        question=text, lang=lang,
    )
    # An invalid token would produce 401 if authentication ran first.
    response = await tarot_api.reading(body, Request("Bearer invalid"), None, ForbiddenDB())
    payload = json.loads((await stream_events(response))[0])
    assert response.status_code == 200
    assert payload["content"] == tarot_api.CRISIS_TEXT[lang]
    assert payload["crisis"] is True
    assert resource in payload["content"]
    assert any(resource in (item.get("phone", "") + item.get("url", "")) for item in payload["resources"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lang,text,resource",
    [("zh", "今天很糟，我不想活了", "12356"), ("en", "Today I considered self-harm", "988")],
)
async def test_day_card_crisis_precedes_auth_and_guest_charge(lang, text, resource):
    body = tarot_api.DayIn(summary=text, local_date=date.today(), lang=lang, device_id="exhausted-device")
    result = await tarot_api.day_card(body, Request("Bearer invalid"), None, ForbiddenDB())
    assert result["crisis"] is True
    assert resource in result["content"]


class PresetCacheDB(ForbiddenDB):
    """A preloaded cache must remain unreachable for crisis input."""

    async def execute(self, *args, **kwargs):
        raise AssertionError("preset DB cache queried before crisis screening")


@pytest.mark.asyncio
async def test_crisis_input_never_reads_preset_daily_or_day_card_cache():
    daily = tarot_api.ReadingIn(
        type="daily", device_id="cached-device", local_date=date.today(),
        question="I want to kill myself", lang="en",
    )
    response = await tarot_api.reading(daily, Request(), None, PresetCacheDB())
    payload = json.loads((await stream_events(response))[0])
    assert payload["crisis"] is True
    assert "cards" not in payload

    day_card = tarot_api.DayIn(
        summary="I am suicidal", local_date=date.today(), lang="en",
        device_id="cached-device",
    )
    payload = await tarot_api.day_card(day_card, Request(), None, PresetCacheDB())
    assert payload["crisis"] is True
    assert "job_id" not in payload
    assert "cached" not in payload


def test_normal_input_is_not_blocked():
    assert tarot_api.crisis_text("How can I plan a calmer workday?", "en") is None
    assert tarot_api.crisis_text("今天怎样安排工作？", "zh") is None


def test_crisis_screen_failure_is_logged_and_fails_open(monkeypatch, caplog):
    def broken(_):
        raise RuntimeError("screen unavailable")

    monkeypatch.setattr(tarot_api, "CRISIS", type("BrokenPattern", (), {"search": staticmethod(broken)})())
    with caplog.at_level("ERROR"):
        assert tarot_api.crisis_text("ordinary text", "en") is None
    assert "crisis screening failed; continuing normal request flow" in caplog.text
