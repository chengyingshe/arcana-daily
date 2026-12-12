"""Targeted v2.13.1 daily-once acceptance tests."""
import json
import os
import uuid
from datetime import date, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import tarot_api as api
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import DailyDraw, LedgerEntry, User
from app.services.auth_service import create_access_token


@pytest_asyncio.fixture
async def fixture(monkeypatch):
    url = os.getenv("BILLING_TEST_DATABASE_URL")
    if not url:
        pytest.skip("requires disposable BILLING_TEST_DATABASE_URL")
    engine = create_async_engine(url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.exec_driver_sql("ALTER TABLE readings ADD COLUMN IF NOT EXISTS local_date DATE")
        await conn.exec_driver_sql("ALTER TABLE readings ADD COLUMN IF NOT EXISTS lang VARCHAR(8)")
    async def database():
        async with sessions() as db:
            yield db
            await db.commit()
    async def chat(*args):
        yield "Saved fixture reflection."
    monkeypatch.setitem(app.dependency_overrides, get_db, database)
    monkeypatch.setattr(api, "async_session_factory", sessions)
    monkeypatch.setattr(api, "reading_rate_limit", AsyncMock())
    monkeypatch.setattr(api, "crisis_screen", AsyncMock(return_value=None))
    monkeypatch.setattr(api, "_stream_chat", chat)
    monkeypatch.setattr(settings, "CREDITS_ENABLED", False)
    monkeypatch.setattr(settings, "BILLING_ENABLED", False)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://fixture.test") as client:
            yield client, sessions
    finally:
        app.dependency_overrides.pop(get_db, None)
        await engine.dispose()


async def user_and_headers(sessions, role="user"):
    uid = uuid.uuid4()
    async with sessions.begin() as db:
        db.add(User(id=uid, email=f"{uid}@example.test", name="Fixture", role=role, plan="free"))
    return uid, {"Authorization": "Bearer " + create_access_token(uid)}


async def count_rows(sessions, model):
    async with sessions() as db:
        return (await db.execute(select(func.count()).select_from(model))).scalar_one()


def sse(response):
    return [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]


@pytest.mark.asyncio
async def test_guest_daily_second_post_replays_same_card_and_ledger(fixture):
    client, sessions = fixture
    body = {"device_id": "daily-guest-" + uuid.uuid4().hex, "local_date": str(date.today()), "lang": "en"}
    before = await count_rows(sessions, DailyDraw)
    first = await client.post("/api/daily", json=body)
    second = await client.post("/api/daily", json=body)
    assert first.status_code == second.status_code == 200
    assert first.json()["card"]["slug"] == second.json()["card"]["slug"]
    assert first.json()["already_drawn"] is False and second.json()["already_drawn"] is True
    assert first.json()["ledger"]["serial"] == second.json()["ledger"]["serial"]
    assert await count_rows(sessions, DailyDraw) == before + 1


@pytest.mark.asyncio
async def test_daily_stream_replay_has_cards_done_and_no_llm(fixture, monkeypatch):
    client, sessions = fixture
    body = {"type": "daily", "device_id": "daily-stream-1", "local_date": str(date.today()), "lang": "en"}
    first = await client.post("/api/reading/stream", json=body)
    assert first.status_code == 200 and "[DONE]" in first.text
    calls = 0
    async def forbidden(*args):
        nonlocal calls
        calls += 1
        raise AssertionError("LLM called during daily replay")
    monkeypatch.setattr(api, "_stream_chat", forbidden)
    second = await client.post("/api/reading/stream", json={**body, "question": "changed question"})
    assert second.status_code == 200
    events = sse(second)
    assert json.loads(events[0])["cards"]
    assert "Saved fixture reflection." in second.text
    assert events[-1] == "[DONE]" and calls == 0


@pytest.mark.asyncio
async def test_admin_daily_is_also_idempotent_and_replays(fixture, monkeypatch):
    client, sessions = fixture
    _, headers = await user_and_headers(sessions, "admin")
    before = await count_rows(sessions, DailyDraw)
    body = {"device_id": "admin-" + uuid.uuid4().hex, "local_date": str(date.today()), "lang": "en"}
    first = await client.post("/api/daily", json=body, headers=headers)
    second = await client.post("/api/daily", json=body, headers=headers)
    assert first.status_code == second.status_code == 200
    assert second.json()["already_drawn"] is True
    assert first.json()["card"]["slug"] == second.json()["card"]["slug"]
    assert await count_rows(sessions, DailyDraw) == before + 1


@pytest.mark.asyncio
@pytest.mark.parametrize("path,body", [
    ("/api/daily", {"device_id": "date-daily", "lang": "en"}),
    ("/api/reading/stream", {"type": "daily", "device_id": "date-stream", "lang": "en"}),
    ("/api/day-card", {"summary": "ordinary reflection", "device_id": "date-card", "lang": "en"}),
])
async def test_date_outside_one_day_rejected(fixture, path, body):
    client, _ = fixture
    response = await client.post(path, json={**body, "local_date": str(date.today() + timedelta(days=2))})
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_next_day_is_new_daily_draw(fixture):
    client, sessions = fixture
    today = date.today()
    before = await count_rows(sessions, DailyDraw)
    device = "cross-day-" + uuid.uuid4().hex
    first = await client.post("/api/daily", json={"device_id": device, "local_date": str(today), "lang": "en"})
    second = await client.post("/api/daily", json={"device_id": device, "local_date": str(today + timedelta(days=1)), "lang": "en"})
    assert first.status_code == second.status_code == 200
    assert second.json()["already_drawn"] is False
    assert await count_rows(sessions, DailyDraw) == before + 2


@pytest.mark.asyncio
async def test_status_does_not_draw_and_replays_saved_reading(fixture):
    client, sessions = fixture
    body = {"device_id": "status-" + uuid.uuid4().hex, "local_date": str(date.today()), "lang": "en"}
    before = await count_rows(sessions, DailyDraw)
    status = await client.get("/api/daily/status", params=body)
    assert status.status_code == 200 and status.json()["already_drawn"] is False
    assert await count_rows(sessions, DailyDraw) == before
    await client.post("/api/reading/stream", json={**body, "type": "daily"})
    status = await client.get("/api/daily/status", params=body)
    assert status.json()["already_drawn"] is True
    assert status.json()["reading"] == "Saved fixture reflection."
    assert await count_rows(sessions, DailyDraw) == before + 1


@pytest.mark.asyncio
async def test_crisis_precedes_invalid_date_for_stream_and_day_card(fixture, monkeypatch):
    client, _ = fixture
    monkeypatch.setattr(api, "crisis_screen", AsyncMock(return_value=api.CRISIS_TEXT["en"]))
    bad = str(date.today() + timedelta(days=2))
    stream = await client.post("/api/reading/stream", json={"type": "daily", "device_id": "crisis-date-1", "local_date": bad, "question": "I want to die", "lang": "en"})
    day = await client.post("/api/day-card", json={"summary": "I want to die", "device_id": "crisis-date-2", "local_date": bad, "lang": "en"})
    assert stream.status_code == day.status_code == 200
    assert api.CRISIS_TEXT["en"] in stream.text
    assert day.json()["crisis"] is True
