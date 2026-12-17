from __future__ import annotations

import hashlib
import hmac
import json
import os
os.environ.setdefault("DATA_DIR", "/tmp/tarot-test-data")
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import uuid

import pytest
from fastapi import HTTPException

from app.config import settings
from app.models import Subscription, User, WebhookEvent
from app.routers import billing
from app import tarot_api
from app.services.billing_service import subscription_is_pro

WEBHOOK_SECRET = "whsec_" + "c3RyaXBlLXRlc3Qtc2VjcmV0"


@pytest.fixture(autouse=True)
def isolated_billing_secrets(monkeypatch):
    monkeypatch.setattr(settings, "BILLING_ENABLED", True)
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "sk_test_dummy")
    monkeypatch.setattr(settings, "STRIPE_WEBHOOK_SECRET", WEBHOOK_SECRET)
    monkeypatch.setattr(settings, "STRIPE_PRICE_ID", "price_test_pro")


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

    async def execute(self, statement, parameters=None):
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


def signed_request(payload, secret=WEBHOOK_SECRET, timestamp=None):
    body = json.dumps(payload, separators=(",", ":")).encode()
    timestamp = int(time.time()) if timestamp is None else timestamp
    signature = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return FakeRequest(body, {"stripe-signature": f"t={timestamp},v1={signature}"})


def fake_stripe(monkeypatch, *, create=None, modify=None):
    fake = SimpleNamespace(
        api_key=None,
        checkout=SimpleNamespace(Session=SimpleNamespace(
            create=create or (lambda **kwargs: SimpleNamespace(url="https://checkout.test/session")))),
        Subscription=SimpleNamespace(modify=modify or (lambda sid, **kwargs: {})),
        Webhook=billing.stripe.Webhook,
    )
    monkeypatch.setattr(billing, "stripe", fake)
    return fake


@pytest.mark.asyncio
async def test_webhook_active_and_duplicate():
    user = User(id=uuid.uuid4(), email="member@example.com", name="Member", plan="free")
    db = FakeDB(user=user)
    payload = {"id": "evt_123", "type": "checkout.session.completed", "data": {"object": {
        "id": "cs_123", "object": "checkout.session",
        "client_reference_id": str(user.id), "customer": "cus_123",
        "subscription": "sub_123", "payment_status": "paid",
        "metadata": {"user_id": str(user.id)},
    }}}
    response = await billing.webhook(signed_request(payload), db)
    assert response == {"ok": True}
    assert db.subscription.status == "active"
    assert user.plan == "pro"
    event = next(x for x in db.added if isinstance(x, WebhookEvent))
    assert event.webhook_id == "stripe:evt_123"
    db.event = event
    duplicate = await billing.webhook(signed_request(payload), db)
    assert duplicate == {"ok": True, "duplicate": True}


@pytest.mark.asyncio
async def test_webhook_invalid_signature():
    request = FakeRequest(b"{}", {"stripe-signature": f"t={int(time.time())},v1=forged"})
    with pytest.raises(HTTPException) as error:
        await billing.webhook(request, FakeDB())
    assert error.value.status_code == 400


@pytest.mark.asyncio
async def test_webhook_without_stripe_signature_header_rejected():
    # Only Stripe-signed deliveries are accepted; legacy provider headers
    # (webhook-id/webhook-signature) no longer route anywhere.
    request = FakeRequest(b'{"type":"subscription.active"}', {
        "webhook-id": "evt_old", "webhook-timestamp": str(int(time.time())),
        "webhook-signature": "v1,whatever",
    })
    db = FakeDB()
    with pytest.raises(HTTPException) as error:
        await billing.webhook(request, db)
    assert error.value.status_code == 400
    assert not db.added


@pytest.mark.asyncio
async def test_checkout_disabled(monkeypatch):
    monkeypatch.setattr(settings, "BILLING_ENABLED", False)
    user = User(id=uuid.uuid4(), email="member@example.com", name="Member")
    with pytest.raises(HTTPException) as error:
        await billing.checkout(user, FakeDB(user=user))
    assert error.value.status_code == 503


@pytest.mark.asyncio
async def test_checkout_already_pro(monkeypatch):
    fake_stripe(monkeypatch)
    user = User(id=uuid.uuid4(), email="member@example.com", name="Member", plan="pro")
    with pytest.raises(HTTPException) as error:
        await billing.checkout(user, FakeDB(user=user))
    assert error.value.status_code == 409


@pytest.mark.asyncio
async def test_checkout_success(monkeypatch):
    user = User(id=uuid.uuid4(), email="member@example.com", name="Member", plan="free")

    def create(**kwargs):
        assert kwargs["metadata"]["user_id"] == str(user.id)
        assert kwargs["allowed_payment_method_types"] == ["card", "link"]
        assert kwargs["adaptive_pricing"] == {"enabled": False}
        return SimpleNamespace(url="https://checkout.test/session")

    fake_stripe(monkeypatch, create=create)
    assert await billing.checkout(user, FakeDB(user=user)) == {"checkout_url": "https://checkout.test/session"}


@pytest.mark.asyncio
async def test_cancel_keeps_access_until_end(monkeypatch):
    user = User(id=uuid.uuid4(), email="member@example.com", name="Member", plan="pro")
    sub = Subscription(user_id=user.id, plan="pro", status="active", stripe_subscription_id="sub_test", current_period_end=datetime.now(timezone.utc)+timedelta(days=1))

    def modify(subscription_id, **kwargs):
        assert subscription_id == "sub_test"
        assert kwargs["cancel_at_period_end"] is True
        return {}

    fake_stripe(monkeypatch, modify=modify)
    result = await billing.cancel(user, FakeDB(user=user, subscription=sub))
    assert result["plan"] == "pro"
    assert result["status"] == "canceled"
    assert result["cancel_at_period_end"] is True


@pytest.mark.asyncio
async def test_stale_webhook_rejected_without_mutation():
    payload = {"id": "evt_old", "type": "checkout.session.completed", "data": {"object": {}}}
    stale = int(time.time()) - 3600  # beyond Stripe's 300s tolerance
    db = FakeDB()
    with pytest.raises(HTTPException) as err:
        await billing.webhook(signed_request(payload, timestamp=stale), db)
    assert err.value.status_code == 400
    assert not db.added


@pytest.mark.asyncio
@pytest.mark.parametrize("event_type,obj,status,plan", [
    ("customer.subscription.updated", {"status": "active", "cancel_at_period_end": True}, "canceled", "pro"),
    ("customer.subscription.updated", {"status": "past_due", "cancel_at_period_end": False}, "past_due", "free"),
    ("customer.subscription.updated", {"status": "active", "cancel_at_period_end": False}, "active", "pro"),
    ("customer.subscription.deleted", {"status": "canceled"}, "canceled", "free"),
    ("invoice.payment_failed", {}, "past_due", "free"),
])
async def test_subscription_lifecycle_webhooks(event_type, obj, status, plan):
    user = User(id=uuid.uuid4(), email="member@example.com", name="Member", plan="pro")
    period_end = datetime.now(timezone.utc) + (timedelta(days=1) if plan == "pro" else -timedelta(days=1))
    sub = Subscription(user_id=user.id, plan="pro", status="active", stripe_subscription_id="sub_test", current_period_end=period_end)
    db = FakeDB(user=user, subscription=sub)
    obj = {"id": "sub_test", "object": "subscription", "customer": "cus_test",
           "metadata": {"user_id": str(user.id)},
           "current_period_end": int(period_end.timestamp()), **obj}
    if event_type.startswith("invoice."):
        obj = {"id": "in_test", "object": "invoice", "customer": "cus_test",
               "subscription": "sub_test", "lines": {"data": []}}
    payload = {"id": f"evt_{event_type}_{status}", "type": event_type, "data": {"object": obj}}
    assert await billing.webhook(signed_request(payload), db) == {"ok": True}
    assert sub.status == status
    assert user.plan == plan


@pytest.mark.asyncio
async def test_webhook_secret_from_environment(monkeypatch):
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", WEBHOOK_SECRET)
    from app.config import Settings
    monkeypatch.setattr(billing, "settings", Settings())
    db = FakeDB()
    payload = {"id": "evt_env", "type": "test.event", "data": {"object": {}}}
    assert await billing.webhook(signed_request(payload), db) == {"ok": True}
    assert len(db.added) == 1


@pytest.mark.parametrize("secret_key,price_id,enabled,configured,environment", [
    ("sk_test_dummy", "price_test", True, True, "test_mode"),
    ("sk_live_dummy", "price_live", True, True, "live_mode"),
    ("", "price_test", False, False, "test_mode"),
    ("sk_test_dummy", "", False, False, "test_mode"),
])
def test_billing_configuration_log_has_no_secrets(monkeypatch, caplog, secret_key, price_id, enabled, configured, environment):
    from app.config import Settings
    config = Settings(BILLING_ENABLED=True, STRIPE_SECRET_KEY=secret_key,
                      STRIPE_PRICE_ID=price_id, STRIPE_WEBHOOK_SECRET=WEBHOOK_SECRET)
    monkeypatch.setattr(billing, "settings", config)
    with caplog.at_level("WARNING", logger=billing.__name__):
        billing.log_billing_configuration()
    assert caplog.records[-1].levelname == "WARNING"
    assert caplog.records[-1].getMessage() == (
        f"Stripe billing enabled={enabled} configured={configured} environment={environment}")
    assert WEBHOOK_SECRET not in caplog.text
    if secret_key:
        assert secret_key not in caplog.text


@pytest.mark.asyncio
async def test_webhook_signed_with_wrong_secret_rejected_without_mutation():
    db = FakeDB()
    payload = {"id": "evt_wrong", "type": "checkout.session.completed", "data": {"object": {}}}
    with pytest.raises(HTTPException) as error:
        await billing.webhook(signed_request(payload, secret="whsec_" + "d3Jvbmctc2VjcmV0"), db)
    assert error.value.status_code == 400
    assert not db.added


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["checkout", "cancel"])
@pytest.mark.parametrize("status", [403, 500, 503])
async def test_provider_errors_readable_and_safe(monkeypatch, caplog, operation, status):
    class ProviderError(Exception):
        http_status = status
        code = "PERMISSION_DENIED"

    def fail(*args, **kwargs):
        raise ProviderError("sk_test_dummy customer@example.test")

    fake_stripe(monkeypatch, create=fail, modify=fail)
    user = User(id=uuid.uuid4(), email="member@example.test", name="Test", plan="free")
    sub = Subscription(user_id=user.id, plan="pro", status="active", cancel_at_period_end=False,
                       stripe_subscription_id="sub_test", current_period_end=datetime.now(timezone.utc)+timedelta(days=1))
    db = FakeDB(user=user, subscription=sub if operation == "cancel" else None)
    with caplog.at_level("WARNING"), pytest.raises(HTTPException) as error:
        await getattr(billing, operation)(user, db)
    assert error.value.status_code == 502
    assert error.value.detail["code"] == f"billing_{operation}_unavailable"
    assert "contact support" in error.value.detail["message"]
    assert f"status={status} code=PERMISSION_DENIED" in caplog.text
    assert "sk_test_dummy" not in caplog.text
    assert "customer@example.test" not in caplog.text
    assert sub.status == "active" and not sub.cancel_at_period_end
    assert not db.added


@pytest.mark.parametrize("code", ["sk_test_dummy", "permission\nforged log", {"message": "sk_test_dummy"}, "x" * 100])
def test_provider_log_rejects_unsafe_codes(caplog, code):
    exc = RuntimeError("sk_test_dummy")
    exc.code = code
    with caplog.at_level("WARNING"):
        billing._provider_error("cancel", exc)
    assert "status=unknown code=unknown" in caplog.text
    assert "sk_test_dummy" not in caplog.text


@pytest.mark.asyncio
async def test_forged_signature_http_400_without_database_access():
    import httpx
    from app.main import app
    from app.database import get_db
    db = FakeDB()
    async def database():
        yield db
    app.dependency_overrides[get_db] = database
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post("/api/v1/billing/webhook", content=b'{"type":"checkout.session.completed"}', headers={
                "stripe-signature": f"t={int(time.time())},v1=forged",
            })
        assert response.status_code == 400
        assert response.json() == {"error": "invalid_webhook_signature"}
        assert not db.added
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_cancelled_access_until_period_end_and_expired_access():
    future = Subscription(status="cancelled", plan="pro", current_period_end=datetime.now(timezone.utc) + timedelta(days=1))
    past = Subscription(status="cancelled", plan="pro", current_period_end=datetime.now(timezone.utc) - timedelta(seconds=1))
    expired = Subscription(status="expired", plan="pro", current_period_end=datetime.now(timezone.utc) + timedelta(days=1))
    assert subscription_is_pro(future)
    assert not subscription_is_pro(past)
    assert not subscription_is_pro(expired)


class CountDB:
    def __init__(self, used):
        self.used = used

    def add(self, row):
        row.id = uuid.uuid4()

    async def flush(self):
        pass

    async def execute(self, statement, parameters=None):
        if "generation_reservations" in str(statement):
            return SimpleNamespace(scalar_one=lambda: 0)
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
    assert error.value.detail["code"] == "free_limit_reached"
    assert error.value.detail["remaining"] == 0
    assert error.value.detail["upgrade"] is True
    assert error.value.detail["reset_at"]


@pytest.mark.asyncio
@pytest.mark.parametrize("feature", ["day_card", "spread"])
async def test_pro_generation_limit(monkeypatch, feature):
    monkeypatch.setattr(settings, "BILLING_ENABLED", False)
    user = User(id=uuid.uuid4(), plan="pro")
    await tarot_api.generation_daily_limit(CountDB(4), user, feature)
    with pytest.raises(HTTPException) as error:
        await tarot_api.generation_daily_limit(CountDB(5), user, feature)
    assert error.value.status_code == 402
    assert error.value.detail["upgrade"] is False
    assert error.value.detail["upgrade_url"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [1, 3])
async def test_free_spread_config_with_checkout_disabled(monkeypatch, limit):
    monkeypatch.setattr(settings, "BILLING_ENABLED", False)
    monkeypatch.setattr(settings, "FREE_SPREAD_DAILY_LIMIT", limit)
    user = User(id=uuid.uuid4(), plan="free")
    await tarot_api.generation_daily_limit(CountDB(limit - 1), user, "spread")
    with pytest.raises(HTTPException) as error:
        await tarot_api.generation_daily_limit(CountDB(limit), user, "spread")
    assert error.value.status_code == 402
    assert error.value.detail["upgrade"] is True


@pytest.mark.asyncio
async def test_guest_flow_unchanged(monkeypatch):
    monkeypatch.setattr(settings, "GUEST_FREE_TRIES", 3)
    row = SimpleNamespace(tries=3)

    class GuestDB:
        async def execute(self, statement, parameters=None):
            return SimpleNamespace(scalar_one_or_none=lambda: row)

    with pytest.raises(HTTPException) as error:
        await tarot_api.charge(GuestDB(), None, "device-1234", 1, "day_card")
    assert error.value.status_code == 429
    assert error.value.detail == "guest_free_tries_exhausted"


@pytest.mark.asyncio
async def test_expired_cancel_does_not_reuse_cached_pro_plan():
    from app.services.billing_service import user_is_pro
    user = User(id=uuid.uuid4(), email="member@example.com", name="Member", plan="pro")
    sub = Subscription(user_id=user.id, plan="pro", status="canceled", current_period_end=datetime.now(timezone.utc)-timedelta(seconds=1))
    assert not await user_is_pro(FakeDB(user=user, subscription=sub), user)


@pytest.mark.asyncio
async def test_maintenance_recovery_only_releases_pending_free_jobs():
    from app.services.billing_service import recover_interrupted_generations
    statements = []
    class DB:
        async def execute(self, statement):
            statements.append(str(statement))
            return SimpleNamespace(rowcount=2)
    assert await recover_interrupted_generations(DB()) == {"reservations_released":2,"jobs_failed":2}
    assert "generation_reservations.status" in statements[0]
    assert "day_cards.charged IS false" in statements[1]
    assert "day_cards.user_id IS NOT NULL" in statements[1]
    assert all("ledger" not in statement and "credits" not in statement for statement in statements)
