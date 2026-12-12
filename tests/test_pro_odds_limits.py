"""Exercise v2.13 public endpoints in a disposable PostgreSQL database."""
import json
import os
import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import tarot_api as api
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import DailyDraw, LedgerEntry, Subscription, User
from app.services.auth_service import create_access_token
from app.services.ledger_service import append_entry


@pytest_asyncio.fixture
async def fixture(monkeypatch):
    url = os.getenv('BILLING_TEST_DATABASE_URL')
    if not url:
        pytest.skip('requires disposable BILLING_TEST_DATABASE_URL')
    engine = create_async_engine(url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def database():
        async with sessions() as db:
            yield db
            await db.commit()

    async def chat(*args):
        yield 'Fixture reflection.'

    monkeypatch.setitem(app.dependency_overrides, get_db, database)
    monkeypatch.setattr(api, 'async_session_factory', sessions)
    monkeypatch.setattr(api, 'reading_rate_limit', AsyncMock())
    monkeypatch.setattr(api, 'crisis_screen', AsyncMock(side_effect=lambda summary, lang: 'Safety support' if 'fixture-crisis' in summary else None))
    monkeypatch.setattr(api, '_stream_chat', chat)
    monkeypatch.setattr(api, 'roll_genesis', lambda *a, **kw: False)
    monkeypatch.setattr(api, '_day_concept', AsyncMock(return_value=dict(
        image_prompt='fixture scene', card_name_en='Fixture Card', card_name_zh='Fixture Card',
        name_local='Fixture Card', epithet_en='Fixture', epithet_zh='Fixture', archetype_slug='the-fool')))
    monkeypatch.setattr(api, '_day_image', AsyncMock(return_value='/assets/cards/the-fool.webp'))
    monkeypatch.setattr(api, '_day_reading', AsyncMock(return_value=dict(reading='Fixture reflection.', reflection_question='What stood out?')))
    monkeypatch.setattr(settings, 'CREDITS_ENABLED', False)
    monkeypatch.setattr(settings, 'BILLING_ENABLED', False)
    monkeypatch.setattr(settings, 'FREE_SPREAD_DAILY_LIMIT', 3)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://fixture.test') as client:
            yield client, sessions
    finally:
        await engine.dispose()


async def create_user(sessions, plan, role='user'):
    uid = uuid.uuid4()
    async with sessions.begin() as db:
        db.add(User(id=uid, email=f'{uid}@example.test', name='Fixture', role=role, plan='free'))
        if plan == 'pro':
            await db.flush()
            db.add(Subscription(user_id=uid, plan='pro', status='active'))
    return uid, {'Authorization': 'Bearer ' + create_access_token(uid)}


@pytest.mark.asyncio
@pytest.mark.parametrize('plan,role,feature,limit', [
    ('free', 'user', 'day_card', 1), ('free', 'user', 'spread', 3),
    ('pro', 'user', 'day_card', 5), ('pro', 'user', 'spread', 5),
    ('free', 'admin', 'day_card', None), ('free', 'admin', 'spread', None),
])
async def test_http_limits(fixture, monkeypatch, plan, role, feature, limit):
    client, sessions = fixture
    uid, headers = await create_user(sessions, plan, role)
    body = {'device_id': f'fixture-{uid}', 'local_date': date.today().isoformat(), 'lang': 'en'}
    path = '/api/day-card' if feature == 'day_card' else '/api/reading/stream'
    extra = {'summary': 'Fixture day'} if feature == 'day_card' else {'type': 'spread', 'question': 'Fixture question'}

    async def send(**overrides):
        return await client.post(path, json={**body, **extra, **overrides}, headers=headers)

    async def used():
        response = await client.get('/api/v1/billing/status', headers=headers)
        assert response.status_code == 200
        return response.json()['limits'][feature]

    if feature == 'day_card':
        api._day_image.side_effect = RuntimeError('fixture failure')
        failed = (await send()).json()
        assert (await client.get('/api/day-card/' + failed['job_id'])).json()['status'] == 'failed'
        api._day_image.side_effect = None
    else:
        record_event = api.record_event
        monkeypatch.setattr(api, 'record_event', AsyncMock(side_effect=RuntimeError('fixture failure')))
        assert 'generation failed' in (await send()).text
        monkeypatch.setattr(api, 'record_event', record_event)
    assert (await used())['used'] == (await used())['pending'] == 0

    for _ in range(limit if limit is not None else 6):
        success = await send()
        assert success.status_code == 200, success.text
        if feature == 'day_card':
            result = (await client.get('/api/day-card/' + success.json()['job_id'])).json()
            assert result['status'] == 'done' and result['rarity'] in api.RANK
        else:
            assert '[DONE]' in success.text
            card_event = json.loads(success.text.split('\n\n')[0].removeprefix('data: '))
            serial = card_event['cards'][0]['ledger']['serial']
            result = (await client.get(f'/api/ledger/verify/{serial}')).json()
        assert result['odds_table'] == f'{plan}-v1'

    if limit is not None:
        blocked = await send()
        assert blocked.status_code == 402
        assert blocked.json()['code'] == 'free_limit_reached'
        assert blocked.json()['upgrade'] is (plan == 'free')
        assert blocked.json()['used'] == limit
    support = await send(**{'summary' if feature == 'day_card' else 'question': 'fixture-crisis'})
    assert support.status_code == 200 and 'Safety support' in support.text
    assert (await used())['used'] == (limit if limit is not None else 6)


@pytest.mark.asyncio
async def test_daily_upgrade_expiry_and_legacy_ledger(fixture):
    client, sessions = fixture
    uid, headers = await create_user(sessions, 'free')
    day = date.today()
    body = {'device_id': f'fixture-{uid}', 'local_date': day.isoformat(), 'lang': 'en'}
    initial = (await client.post('/api/daily', json=body, headers=headers)).json()
    assert initial['odds_table'] == 'free-v1'
    async with sessions.begin() as db:
        db.add(Subscription(user_id=uid, plan='pro', status='active'))
    repeated = (await client.post('/api/daily', json=body, headers=headers)).json()
    for field in ('card', 'rarity', 'foil', 'odds_table', 'ledger'):
        assert repeated[field] == initial[field]
    stream = await client.post('/api/reading/stream', json={**body, 'type': 'daily'}, headers=headers)
    assert json.loads(stream.text.split('\n\n')[0].removeprefix('data: '))['cards'][0]['ledger'] == initial['ledger']

    async def draw_on(offset):
        response = await client.post('/api/daily', json={**body, 'local_date': (day + timedelta(days=offset)).isoformat()}, headers=headers)
        assert response.status_code == 200
        draw = response.json()
        info = (await client.get(f"/api/ledger/verify/{draw['ledger']['serial']}")).json()
        assert info['chain_valid'] and info['merkle_valid']
        assert info['payload']['odds_table'] == draw['odds_table'] == info['odds_table']
        return draw['odds_table']

    assert await draw_on(1) == 'pro-v1'
    async with sessions.begin() as db:
        sub = (await db.execute(select(Subscription).where(Subscription.user_id == uid))).scalar_one()
        sub.status = 'canceled'
        sub.current_period_end = datetime.now(timezone.utc) - timedelta(seconds=1)
        legacy = await append_entry(db, user_id=uid, device_id=None, entry_date=day - timedelta(days=1),
                                    kind='daily', card_slug='the-fool', reversed=False, payload={})
        db.add(DailyDraw(user_id=uid, local_date=day - timedelta(days=1), card_slug='the-fool'))
    # v2.13.1 rejects dates more than one day from the server date.
    rejected = await client.post('/api/daily', json={**body, 'local_date': (day + timedelta(days=2)).isoformat()}, headers=headers)
    assert rejected.status_code == 400
    legacy_info = (await client.get(f'/api/ledger/verify/{legacy.id}')).json()
    assert legacy_info['odds_table'] == 'free-v1' and legacy_info['chain_valid']
    assert 'odds_table' not in legacy_info['payload']
    async with sessions() as db:
        rows = list(await db.scalars(select(LedgerEntry).where(LedgerEntry.user_id == uid, LedgerEntry.entry_date == day)))
        assert len(rows) == 1
