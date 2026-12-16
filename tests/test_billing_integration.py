"""Opt-in tests against a disposable PostgreSQL database, never production."""
import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone

os.environ.setdefault("DATA_DIR", "/tmp/tarot-test-data")
import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.database import Base
from app.config import settings
from app.models import User, Reading, DayCard, Subscription
from app.services.billing_service import reserve_generation, finish_generation, usage_limits, user_is_pro, day_bounds

URL = os.getenv("BILLING_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="requires disposable BILLING_TEST_DATABASE_URL")


@pytest.mark.asyncio
@pytest.mark.parametrize("feature,limit", [("day_card", 1), ("spread", 3)])
async def test_atomic_allowance_success_failure_and_reset(monkeypatch, feature, limit):
    monkeypatch.setattr(settings, "BILLING_ENABLED", True)
    engine = create_async_engine(URL)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    uid = uuid.uuid4()
    async with sessions.begin() as db:
        db.add(User(id=uid, email=f"{uid}@example.test", name="Test", role="user", plan="free"))

    async def attempt():
        async with sessions.begin() as db:
            user = await db.get(User, uid)
            try:
                return await reserve_generation(db, user, feature)
            except HTTPException as exc:
                assert exc.status_code == 402
                assert exc.detail["code"] == "free_limit_reached"
                return None

    results = await asyncio.gather(*(attempt() for _ in range(10)))
    ids = [r for r in results if r]
    assert len(ids) == limit
    async with sessions.begin() as db:
        user = await db.get(User, uid)
        usage = (await usage_limits(db, user))["limits"][feature]
        assert usage["used"] == 0 and usage["pending"] == limit and usage["remaining"] == 0
        await finish_generation(db, ids[0], False)
    replacement = await attempt()
    assert replacement
    ids[0] = replacement
    async with sessions.begin() as db:
        for rid in ids:
            await finish_generation(db, rid, True)
            if feature == "spread":
                db.add(Reading(user_id=uid, type="spread", cards=[], content="test", source="web"))
            else:
                db.add(DayCard(user_id=uid, local_date=datetime.now().date(), summary_hash="test", lang="en", status="done", finished_at=datetime.now(timezone.utc), source="web", charged=False))
    assert await attempt() is None
    async with sessions.begin() as db:
        user = await db.get(User, uid)
        usage = (await usage_limits(db, user))["limits"][feature]
        assert usage["used"] == limit and usage["pending"] == 0
        tomorrow = day_bounds(datetime.now(timezone.utc) + timedelta(days=1))
        assert await reserve_generation(db, user, feature, bounds=tomorrow)
        sub = Subscription(user_id=uid, status="canceled", plan="pro", current_period_end=datetime.now(timezone.utc)+timedelta(days=1))
        db.add(sub)
        await db.flush()
        assert await user_is_pro(db, user)
        # Earlier successful draws and the still-pending reservation both count.
        for _ in range(5 - limit - 1):
            assert await reserve_generation(db, user, feature)
        with pytest.raises(HTTPException) as exhausted:
            await reserve_generation(db, user, feature)
        assert exhausted.value.detail["upgrade"] is False
        sub.current_period_end = datetime.now(timezone.utc)-timedelta(seconds=1)
        user.plan = "pro"
        await db.flush()
        assert not await user_is_pro(db, user)
        with pytest.raises(HTTPException):
            await reserve_generation(db, user, feature)
        user.role = "admin"
        assert await reserve_generation(db, user, feature)
    await engine.dispose()


@pytest.mark.asyncio
async def test_concurrent_webhook_is_idempotent(monkeypatch):
    import hashlib
    import hmac
    import json
    import time
    from sqlalchemy import select, func
    from app.models import WebhookEvent
    from app.routers.billing import webhook
    secret = "whsec_" + "c3RyaXBlLXRlc3Qtc2VjcmV0"
    monkeypatch.setattr(settings, "STRIPE_WEBHOOK_SECRET", secret)
    engine = create_async_engine(URL)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as c:
        await c.run_sync(Base.metadata.create_all)
    uid, event_id = uuid.uuid4(), f"evt_{uuid.uuid4().hex}"
    async with sessions.begin() as db:
        db.add(User(id=uid, email=f"{uid}@example.test", name="Webhook", plan="free"))
    body = json.dumps({"id": event_id, "type": "checkout.session.completed",
                       "data": {"object": {"id": "cs_test", "object": "checkout.session",
                                           "client_reference_id": str(uid),
                                           "customer": "cus_test", "subscription": f"sub_{uuid.uuid4().hex}",
                                           "payment_status": "paid",
                                           "metadata": {"user_id": str(uid)}}}}).encode()
    timestamp = int(time.time())
    signature = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    headers = {"stripe-signature": f"t={timestamp},v1={signature}"}
    class Request:
        def __init__(self):
            self.headers = headers
        async def body(self):
            return body
    async def deliver():
        async with sessions.begin() as db:
            return await webhook(Request(), db)
    results = await asyncio.gather(*(deliver() for _ in range(8)))
    assert sum(not r.get("duplicate") for r in results) == 1
    async with sessions() as db:
        assert (await db.execute(select(func.count(WebhookEvent.webhook_id)).where(WebhookEvent.webhook_id == f"stripe:{event_id}"))).scalar_one() == 1
        user = await db.get(User, uid)
        assert await user_is_pro(db, user)
    await engine.dispose()
