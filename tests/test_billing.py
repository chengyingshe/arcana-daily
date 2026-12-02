from __future__ import annotations

import json
import os
os.environ.setdefault("DATA_DIR", "/tmp/tarot-test-data")
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import uuid

import pytest
from fastapi import HTTPException
from standardwebhooks import Webhook

from app.config import settings
from app.models import Subscription, User, WebhookEvent
from app.routers import billing
from app import tarot_api
from app.services.billing_service import subscription_is_pro


class FakeResult:
    def __init__(self, value=None):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class FakeDB:
    def __init__(self, user=None, subscription=None, event=None):
        self.user = user
        self.subscription = subscription
        self.event = event
        self.added = []

    async def get(self, model, key):
        if model is WebhookEvent:
            return self.event
        if model is User:
            return self.user if self.user and self.user.id == key else None
        return None

    async def execute(self, statement):
        text = str(statement)
        if "FROM subscriptions" in text:
            return FakeResult(self.subscription)
        if "FROM users" in text:
            return FakeResult(self.user)
        return FakeResult(None)

    def add(self, value):
        self.added.append(value)
        if isinstance(value, Subscription):
            self.subscription = value


class FakeRequest:
    def __init__(self, body: bytes, headers: dict[str, str]):
        self._body = body
        self.headers = headers

    async def body(self):
        return self._body


def signed_request(payload, secret="whsec_" + "dGVzdC1zZWNyZXQ"):
    body = json.dumps(payload, separators=(",", ":")).encode()
    webhook_id = "evt_123"
    timestamp = datetime.now(timezone.utc)
    signature = Webhook(secret).sign(webhook_id, timestamp, body)
    return FakeRequest(body, {
        "webhook-id": webhook_id,
        "webhook-timestamp": str(int(timestamp.timestamp())),
        "webhook-signature": signature,
    })


@pytest.mark.asyncio
async def test_webhook_active_and_duplicate(monkeypatch):
    user = User(id=uuid.uuid4(), email="member@example.com", name="Member", plan="free")
    db = FakeDB(user=user)
    secret = "whsec_" + "dGVzdC1zZWNyZXQ"
    monkeypatch.setattr(settings, "DODO_WEBHOOK_KEY", secret)
    payload = {"type": "subscription.active", "data": {
        "subscription_id": "sub_123", "customer_id": "cus_123",
        "metadata": {"user_id": str(user.id)},
        "next_billing_date": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
    }}
    response = await billing.webhook(signed_request(payload, secret), db)
    assert response == {"ok": True}
    assert db.subscription.status == "active"
    assert user.plan == "pro"
    event = next(x for x in db.added if isinstance(x, WebhookEvent))
    db.event = event
    duplicate = await billing.webhook(signed_request(payload, secret), db)
    assert duplicate == {"ok": True, "duplicate": True}


@pytest.mark.asyncio
async def test_webhook_invalid_signature(monkeypatch):
    monkeypatch.setattr(settings, "DODO_WEBHOOK_KEY", "whsec_" + "dGVzdC1zZWNyZXQ")
    request = FakeRequest(b"{}", {"webhook-id": "bad", "webhook-timestamp": str(int(datetime.now().timestamp())), "webhook-signature": "v1,bad"})
    with pytest.raises(HTTPException) as error:
        await billing.webhook(request, FakeDB())
    assert error.value.status_code == 400


def test_cancelled_access_until_period_end_and_expired_access():
    future = Subscription(status="cancelled", plan="pro", current_period_end=datetime.now(timezone.utc) + timedelta(days=1))
    past = Subscription(status="cancelled", plan="pro", current_period_end=datetime.now(timezone.utc) - timedelta(seconds=1))
    expired = Subscription(status="expired", plan="pro", current_period_end=datetime.now(timezone.utc) + timedelta(days=1))
    assert subscription_is_pro(future)
    assert not subscription_is_pro(past)
    assert not subscription_is_pro(expired)


@pytest.mark.asyncio
async def test_checkout_disabled(monkeypatch):
    monkeypatch.setattr(settings, "BILLING_ENABLED", False)
    user = User(id=uuid.uuid4(), email="member@example.com", name="Member")
    with pytest.raises(HTTPException) as error:
        await billing.checkout(user, FakeDB(user=user))
    assert error.value.status_code == 503


@pytest.mark.asyncio
async def test_checkout_already_pro(monkeypatch):
    monkeypatch.setattr(settings, "BILLING_ENABLED", True)
    monkeypatch.setattr(settings, "DODO_API_KEY", "test-key")
    monkeypatch.setattr(settings, "DODO_PRODUCT_ID", "pdt_test")
    user = User(id=uuid.uuid4(), email="member@example.com", name="Member", plan="pro")
    with pytest.raises(HTTPException) as error:
        await billing.checkout(user, FakeDB(user=user))
    assert error.value.status_code == 409


@pytest.mark.asyncio
async def test_checkout_success(monkeypatch):
    monkeypatch.setattr(settings, "BILLING_ENABLED", True)
    monkeypatch.setattr(settings, "DODO_API_KEY", "test-key")
    monkeypatch.setattr(settings, "DODO_PRODUCT_ID", "pdt_test")
    user = User(id=uuid.uuid4(), email="member@example.com", name="Member", plan="free")

    class Sessions:
        async def create(self, **kwargs):
            assert kwargs["metadata"]["user_id"] == str(user.id)
            return SimpleNamespace(checkout_url="https://checkout.test/session")

    monkeypatch.setattr(billing, "_client", lambda: SimpleNamespace(checkout_sessions=Sessions()))
    assert await billing.checkout(user, FakeDB(user=user)) == {"checkout_url": "https://checkout.test/session"}


class CountDB:
    def __init__(self, used):
        self.used = used

    async def execute(self, statement):
        if "FROM subscriptions" in str(statement):
            return SimpleNamespace(scalar_one_or_none=lambda: None)
        return SimpleNamespace(scalar_one=lambda: self.used)


@pytest.mark.asyncio
async def test_free_second_day_card_requires_pro(monkeypatch):
    monkeypatch.setattr(settings, "BILLING_ENABLED", True)
    user = User(id=uuid.uuid4(), email="free@example.com", name="Free", plan="free")
    with pytest.raises(HTTPException) as error:
        await tarot_api.generation_daily_limit(CountDB(1), user, "day_card")
    assert error.value.status_code == 402
    assert error.value.detail == {"code": "pro_required", "feature": "day_card", "limit": 1, "used": 1}


@pytest.mark.asyncio
async def test_pro_generation_allowed_within_anti_abuse_cap(monkeypatch):
    monkeypatch.setattr(settings, "BILLING_ENABLED", True)
    user = User(id=uuid.uuid4(), email="pro@example.com", name="Pro", plan="pro")
    await tarot_api.generation_daily_limit(CountDB(19), user, "day_card")
    await tarot_api.generation_daily_limit(CountDB(49), user, "spread")


@pytest.mark.asyncio
async def test_billing_disabled_keeps_old_day_card_limit(monkeypatch):
    monkeypatch.setattr(settings, "BILLING_ENABLED", False)
    monkeypatch.setattr(settings, "DAY_CARD_DAILY_LIMIT", 5)
    user = User(id=uuid.uuid4(), email="free@example.com", name="Free", plan="free")
    await tarot_api.generation_daily_limit(CountDB(4), user, "day_card")
    with pytest.raises(HTTPException) as error:
        await tarot_api.generation_daily_limit(CountDB(5), user, "day_card")
    assert error.value.status_code == 429


@pytest.mark.asyncio
async def test_guest_flow_unchanged(monkeypatch):
    monkeypatch.setattr(settings, "GUEST_FREE_TRIES", 3)
    row = SimpleNamespace(tries=3)

    class GuestDB:
        async def execute(self, statement):
            return SimpleNamespace(scalar_one_or_none=lambda: row)

    with pytest.raises(HTTPException) as error:
        await tarot_api.charge(GuestDB(), None, "device-1234", 1, "day_card")
    assert error.value.status_code == 429
    assert error.value.detail == "guest_free_tries_exhausted"
