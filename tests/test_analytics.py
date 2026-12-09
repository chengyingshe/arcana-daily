"""Run with ANALYTICS_TEST_DATABASE_URL pointing only to a disposable database."""
import os
os.environ.setdefault("DATA_DIR", "/tmp/tarot-test-data")
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.database import Base, get_db
from app.dependencies import get_current_admin, get_current_user_optional
from app.models import User, PageVisit
from app.models.analytics import AnalyticsEvent, VisitorAttribution
from app.routers.analytics import router
from app.services.analytics_service import record_event, record_visit, get_daily_metrics, SHANGHAI, _shanghai_day_bounds
from app.schemas.analytics import ShareEventRequest


def test_privacy_schema_and_input():
    assert set(AnalyticsEvent.__table__.columns.keys()) == {"id", "user_id", "visitor_id", "event", "utm_source", "utm_medium", "utm_campaign", "created_at"}
    from pydantic import ValidationError
    for extra in ({"ip": "127.0.0.1"}, {"fingerprint": "x"}, {"user_id": str(uuid.uuid4())}):
        with pytest.raises(ValidationError):
            ShareEventRequest(visitor_id="random", event="share_click", **extra)
    with pytest.raises(ValidationError):
        ShareEventRequest(visitor_id="random", event="draw_completed")


def test_frontend_guards_and_wiring():
    source = (Path(__file__).parents[1] / "frontend/src/main.jsx").read_text()
    # v2.11 adds a duplicate-submit guard and loading feedback before telemetry.
    share = source[source.index("async function share("):source.index("async function share(") + 700]
    guard = "if(!src||crisis||!localStorage.age_ok||shareBusy)return;"
    assert guard in share
    assert share.index(guard) < share.index("shareEvent('share_click',crisis)")
    # Daily/day/spread now share one export handler; one event per actual download.
    assert "a.click();shareEvent('share_image_download',crisis)" in source
    assert source.count("shareEvent('share_image_download',crisis)") == 1
    assert "{visitor_id:device,path:p,...landingUtm}" in source
    assert "if(crisis||!localStorage.age_ok)return" in source
    mine = source[source.index("function Mine"):source.index("function Odds")]
    assert "if(!selected.image_url||!localStorage.age_ok)return;shareEvent('share_click',false)" in mine
    assert "a.click();shareEvent('share_image_download',false)" in mine
    copy = source[source.index("function CopyButton"):source.index("function Markdown")]
    assert "shareEvent" not in copy  # MCP commands/config are not shared links.



@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("ANALYTICS_TEST_DATABASE_URL"), reason="requires disposable PostgreSQL")
async def test_daily_api_first_touch_privacy_and_denominator():
    engine = create_async_engine(os.environ["ANALYTICS_TEST_DATABASE_URL"])
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("TRUNCATE analytics_events, visitor_attributions, page_visits"))
    uid = uuid.uuid4()
    user = User(id=uid, email=f"{uid}@example.test", name="Analytics test", role="admin")
    async with sessions.begin() as db:
        db.add(user)
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    async def database():
        async with sessions.begin() as db:
            yield db
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_admin] = lambda: user
    app.dependency_overrides[get_current_user_optional] = lambda: user
    today = datetime.now(SHANGHAI).date()
    utm = dict(utm_source="party", utm_medium="footer", utm_campaign="v28_launch")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post('/api/v1/analytics/track', json=dict(visitor_id="v1", path="/", **utm))).status_code == 200
        await client.post('/api/v1/analytics/track', json=dict(visitor_id="v1", path="/mine", utm_source="override"))
        async with sessions.begin() as db:
            await record_event(db, "v1", "draw_completed", uid)
            await record_event(db, "v1", "draw_completed", uid)
            await record_event(db, "other-device", "draw_completed", uid)
            await record_event(db, "anonymous", "draw_completed")
            await record_event(db, "nonsharer", "draw_completed")
        for event in ('share_click', 'share_image_download'):
            response = await client.post('/api/v1/analytics/events', json=dict(visitor_id="v1", event=event, age_confirmed=True, **utm))
            assert response.status_code == 202 and response.json()['recorded']
        # A second device still counts as the same authenticated sharing person.
        await client.post('/api/v1/analytics/events', json=dict(visitor_id="other-device", event="share_link_copy", age_confirmed=True))
        for guard in ({"crisis": True, "age_confirmed": True}, {"age_confirmed": False}):
            r = await client.post('/api/v1/analytics/events', json=dict(visitor_id="v1", event="share_click", **guard))
            assert r.json() == {"recorded": False}
        app.dependency_overrides[get_current_user_optional] = lambda: None
        await client.post('/api/v1/analytics/events', json=dict(visitor_id="anonymous", event="share_click", age_confirmed=True))
        r = await client.get('/api/v1/analytics/stats/daily', params={"day": str(today)})
        assert r.status_code == 200
        metrics = r.json()
        assert metrics['events']['share_click'] == 2
        assert metrics['events']['share_image_download'] == 1
        assert metrics['share_people'] == 2 and metrics['completed_draw_people'] == 3
        assert metrics['share_rate'] == 2 / 3
        party = next(x for x in metrics['by_utm_source'] if x['utm_source'] == 'party')
        assert party == dict(utm_source='party', visits=2, visitors=1, completed_draws=2, shares=2)
        async with sessions.begin() as db:
            visits = (await db.scalars(select(PageVisit).where(PageVisit.visitor_id == 'v1'))).all()
            assert all(all(getattr(row, key) == value for key, value in utm.items()) for row in visits)
            shares = (await db.scalars(select(AnalyticsEvent).where(AnalyticsEvent.visitor_id == 'v1', AnalyticsEvent.event.in_(['share_click', 'share_image_download'])))).all()
            assert len(shares) == 2 and all(row.user_id == uid and row.utm_campaign == 'v28_launch' for row in shares)
            anon = await db.scalar(select(AnalyticsEvent).where(AnalyticsEvent.visitor_id == 'anonymous', AnalyticsEvent.event == 'share_click'))
            assert anon.user_id is None
            await record_visit(db, 'direct', '/')
            await record_visit(db, 'direct', '/cards', utm)
            assert (await db.get(VisitorAttribution, 'direct')).utm_source == ''
            empty = await get_daily_metrics(db, today + timedelta(days=1))
            assert empty['share_rate'] is None and empty['completed_draw_people'] == 0
            start, end = _shanghai_day_bounds(today)
            assert end - start == timedelta(days=1) and start.hour == 16
        print('ANALYTICS_API_EVIDENCE', metrics)
    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("ANALYTICS_TEST_DATABASE_URL"), reason="requires disposable PostgreSQL")
async def test_real_reading_completion_then_share(monkeypatch):
    """Real stream endpoint and PostgreSQL persistence; model/draw providers are doubles."""
    from unittest.mock import AsyncMock
    from app import tarot_api as api
    engine = create_async_engine(os.environ['ANALYTICS_TEST_DATABASE_URL'])
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    uid, visitor = uuid.uuid4(), str(uuid.uuid4())
    user = User(id=uid, email=f'{uid}@example.test', name='Stream test', role='user')
    async with engine.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    async with sessions.begin() as db:
        db.add(user)
        await record_visit(db, visitor, '/', dict(utm_source='party', utm_medium='footer', utm_campaign='v28_launch'))
    async def database():
        async with sessions.begin() as db: yield db
    app = FastAPI()
    app.include_router(api.router)
    app.include_router(router, prefix='/api/v1')
    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user_optional] = lambda: user
    monkeypatch.setattr(api, 'async_session_factory', sessions)
    monkeypatch.setattr(api, 'auth_context', AsyncMock(return_value=(user, 'web')))
    monkeypatch.setattr(api, 'reading_rate_limit', AsyncMock())
    monkeypatch.setattr(api, 'generation_daily_limit', AsyncMock(return_value=None))
    monkeypatch.setattr(api, 'charge', AsyncMock(return_value=None))
    monkeypatch.setattr(api, 'finish_generation', AsyncMock())
    card = dict(api.CARDS[0])
    result = dict(card=card, reversed=False, rarity='common', foil=False, resonance_multiplier=1, resonance_themes=[], ledger=None, stardust_reward=0)
    monkeypatch.setattr(api, 'perform_draw', AsyncMock(return_value=([result]*3, 1)))
    async def chat(*args): yield 'A completed test reflection.'
    monkeypatch.setattr(api, '_stream_chat', chat)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        response = await client.post('/api/reading/stream', json=dict(type='spread', device_id=visitor, local_date=str(datetime.now(SHANGHAI).date()), lang='en'))
        assert response.status_code == 200 and '[DONE]' in response.text
        for event in ('share_click', 'share_image_download'):
            assert (await client.post('/api/v1/analytics/events', json=dict(visitor_id=visitor, event=event, age_confirmed=True))).status_code == 202
    async with sessions() as db:
        events = (await db.scalars(select(AnalyticsEvent).where(AnalyticsEvent.visitor_id == visitor))).all()
        assert sorted(row.event for row in events) == ['draw_completed', 'share_click', 'share_image_download']
        assert all(row.user_id == uid and row.utm_source == 'party' and row.utm_medium == 'footer' and row.utm_campaign == 'v28_launch' for row in events)
        print('STREAM_TO_SHARE_EVIDENCE', {row.event: 1 for row in events}, 'utm=party/footer/v28_launch', 'authenticated=True')
    await engine.dispose()


@pytest.mark.asyncio
async def test_legacy_long_generation_visitor_id_is_bounded(monkeypatch):
    from unittest.mock import AsyncMock, Mock
    from app.services import analytics_service as service
    touch = AsyncMock(return_value=dict(utm_source="", utm_medium="", utm_campaign=""))
    monkeypatch.setattr(service, "first_touch", touch)
    db = Mock()
    db.flush = AsyncMock()
    long_id = "legacy-visitor-" * 100
    await service.record_event(db, long_id, "draw_completed", uuid.uuid4())
    event = db.add.call_args.args[0]
    assert len(event.visitor_id) <= 128 and event.visitor_id.startswith("long-id:")
    assert touch.call_args.args[1] == event.visitor_id
    first = event.visitor_id
    await service.record_event(db, long_id, "draw_completed")
    assert db.add.call_args.args[0].visitor_id == first
    await service.record_event(db, long_id + "different", "draw_completed")
    assert db.add.call_args.args[0].visitor_id != first
