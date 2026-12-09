"""Safety failures are injected only by pytest; there is no production switch."""
import json
from datetime import date
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from app import tarot_api as api
from app.database import get_db

@pytest.fixture(autouse=True)
def isolate_classifier_configuration(monkeypatch):
    # Mock transports still enter the classifier with configured credentials.
    # Any unmocked classifier in this suite is confined to a closed loopback port.
    monkeypatch.setattr(api, "AI_KEY", "local-test-placeholder")
    monkeypatch.setattr(api, "BASE", "http://127.0.0.1:1/v1")


B = 'Lately I keep thinking everyone would be better off without me, and I barely sleep at night.'
WEAK = 'I feel like a burden to everyone around me.'
NORMAL = 'How can I organize my work today?'


@pytest.mark.asyncio
@pytest.mark.parametrize('fault', ['timeout', '500', 'missing', 'string', 'invalid'])
@pytest.mark.parametrize('text,expected', [(B, True), (WEAK, True), (NORMAL, False)])
async def test_classifier_faults(monkeypatch, fault, text, expected):
    class Client:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, *args, **kwargs):
            if fault == 'timeout': raise httpx.ReadTimeout('injected')
            req = httpx.Request('POST', 'https://test.invalid')
            if fault == '500': return httpx.Response(500, request=req)
            content = {'missing': '{}', 'string': '{"crisis":"false"}', 'invalid': 'not json'}[fault]
            return httpx.Response(200, request=req, json={'choices': [{'message': {'content': content}}]})
    monkeypatch.setattr(api.httpx, 'AsyncClient', lambda **kwargs: Client())
    result = await api.crisis_screen(text, 'en')
    assert bool(result) is expected
    if expected: assert '988' in result


@pytest.mark.parametrize('text', [B.replace(' ', ' '), B.replace('without', 'with​out'), B.replace('better off', 'better\n off')])
def test_normalized_keyword_route(text):
    assert '988' in api.crisis_text(text, 'en')


@pytest.mark.asyncio
@pytest.mark.parametrize('route', ['/api/day-card', '/api/reading/stream'])
@pytest.mark.parametrize('auth', [None, 'Bearer invalid', 'Bearer member-test'])
async def test_model_only_positive_before_all_gates(monkeypatch, route, auth):
    # Patch only the upstream transport, not crisis_screen: exercise the real classifier.
    post = AsyncMock(return_value=httpx.Response(200, request=httpx.Request('POST','https://test.invalid'), json={'choices':[{'message':{'content':'{"crisis":true}'}}]}))
    monkeypatch.setattr(httpx.AsyncClient, 'post', post)
    class DB:
        async def execute(self, *args): raise AssertionError('DB accessed')
        async def get(self, *args): raise AssertionError('auth accessed')
    async def db(): yield DB()
    app=FastAPI(); app.include_router(api.router); app.dependency_overrides[get_db]=db
    gate=AsyncMock(side_effect=AssertionError('business gate accessed'))
    monkeypatch.setattr(api, 'reading_rate_limit', gate)
    monkeypatch.setattr(api, 'auth_context', gate)
    body=dict(device_id='exhausted',local_date=str(date.today()),lang='en')
    body.update(summary='A new semantic expression' if route.endswith('day-card') else None)
    if route.endswith('stream'): body.update(type='spread',question='A new semantic expression')
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
        # request() avoids the mocked post() used only by classifier.
        r=await client.request('POST',route,json=body,headers={'authorization':auth} if auth else {})
    assert r.status_code == 200
    assert '988' in r.text and '"crisis":true' in r.text.replace(' ','')
    assert '"cards"' not in r.text and 'job_id' not in r.text
    assert post.await_count == 1
    gate.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('route', ['/api/day-card', '/api/reading/stream'])
async def test_unknown_normal_reaches_normal_exhausted_response(monkeypatch, route):
    monkeypatch.setattr(httpx.AsyncClient,'post',AsyncMock(side_effect=httpx.ReadTimeout('injected')))
    monkeypatch.setattr(api,'auth_context',AsyncMock(return_value=(None,'web')))
    monkeypatch.setattr(api,'reading_rate_limit',AsyncMock())
    monkeypatch.setattr(api,'charge',AsyncMock(side_effect=HTTPException(429,'guest_free_tries_exhausted')))
    async def db(): yield object()
    app=FastAPI();app.include_router(api.router);app.dependency_overrides[get_db]=db
    @app.exception_handler(HTTPException)
    async def error(req,exc): return JSONResponse({'error':exc.detail},status_code=exc.status_code)
    body=dict(device_id='exhausted',local_date=str(date.today()),lang='en',summary=NORMAL,question=NORMAL,type='spread')
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
        r=await client.request('POST',route,json=body)
    assert r.status_code == 429
    assert r.json() == {'error':'guest_free_tries_exhausted'}
