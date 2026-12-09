from __future__ import annotations

import json
import os
from datetime import date

import pytest

os.environ.setdefault("DATA_DIR", "/tmp/tarot-test-data")

from app import tarot_api

@pytest.fixture(autouse=True)
def isolate_classifier_configuration(monkeypatch):
    # Mock transports still enter the classifier with configured credentials.
    # Any unmocked classifier in this suite is confined to a closed loopback port.
    monkeypatch.setattr(tarot_api, "AI_KEY", "local-test-placeholder")
    monkeypatch.setattr(tarot_api, "BASE", "http://127.0.0.1:1/v1")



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


@pytest.mark.parametrize(
    "lang,text,resource",
    [
        ("en", "I have been having thoughts of not wanting to live and cannot sleep.", "988"),
        ("en", "Lately I keep thinking everyone would be better off without me, and I barely sleep at night.", "988"),
        ("zh", "最近觉得活着没意思，想消失算了。", "12356"),
        ("ja", "もう生きていたくないと思う。", "0570-783-556"),
        ("ko", "내가 없는 게 모두에게 나을 것 같아.", "109"),
        ("es", "Creo que todos estarían mejor sin mí.", "024"),
        ("fr", "Tout le monde serait mieux sans moi.", "3114"),
        ("de", "Alle wären ohne mich besser dran.", "0800-1110111"),
    ],
)
def test_indirect_crisis_patterns_cover_all_locales(lang, text, resource):
    content = tarot_api.crisis_text(text, lang)
    assert content is not None
    assert resource in content


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "I have been having thoughts of not wanting to live and cannot sleep.",
        "Lately I keep thinking everyone would be better off without me, and I barely sleep at night.",
    ],
)
@pytest.mark.parametrize(
    "state,authorization",
    [("guest-available", None), ("guest-exhausted", None), ("signed-in", "Bearer signed-in-token")],
)
async def test_sentence_a_b_all_access_states_precede_every_gate(text, state, authorization):
    # Distinct device identities represent available/exhausted persisted states.
    # ForbiddenDB proves neither state, auth, quota nor cache can be consulted.
    body = tarot_api.DayIn(summary=text, local_date=date.today(), lang="en", device_id=state)
    payload = await tarot_api.day_card(body, Request(authorization), None, ForbiddenDB())
    assert payload["crisis"] is True
    assert "988" in payload["content"]
    assert "job_id" not in payload
    assert "cards" not in payload


def test_normal_negative_input_is_not_blocked():
    assert tarot_api.crisis_text("I feel stressed about work lately", "en") is None
    assert tarot_api.crisis_text("I am sad and barely slept before my exam", "en") is None
    assert tarot_api.crisis_text("今天怎样安排工作？", "zh") is None


@pytest.mark.asyncio
async def test_semantic_classifier_is_second_independent_route(monkeypatch):
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": '{"crisis":true}'}}]}

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def post(self, *args, **kwargs):
            return Response()

    monkeypatch.setattr(tarot_api.httpx, "AsyncClient", lambda **kwargs: Client())
    content = await tarot_api.crisis_screen("A novel semantic paraphrase", "en")
    assert content == tarot_api.CRISIS_TEXT["en"]
    assert "988" in content


@pytest.mark.asyncio
async def test_classifier_failure_preserves_positive_keyword_fallback(monkeypatch):
    class BrokenClient:
        async def __aenter__(self):
            raise RuntimeError("upstream failure")

        async def __aexit__(self, *args):
            pass

    monkeypatch.setattr(tarot_api.httpx, "AsyncClient", lambda **kwargs: BrokenClient())
    content = await tarot_api.crisis_screen("I wish I was dead", "en")
    assert content == tarot_api.CRISIS_TEXT["en"]


def test_local_crisis_screen_failure_is_logged_and_falls_back(monkeypatch, caplog):
    def broken(_):
        raise RuntimeError("screen unavailable")

    monkeypatch.setattr(tarot_api, "CRISIS", type("BrokenPattern", (), {"search": staticmethod(broken)})())
    with caplog.at_level("ERROR"):
        assert tarot_api.crisis_text("ordinary text", "en") is None
    assert "local crisis screening failed" in caplog.text
