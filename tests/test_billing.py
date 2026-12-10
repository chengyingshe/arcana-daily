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


@pytest.fixture(autouse=True)
def isolated_billing_secrets(monkeypatch):
    monkeypatch.setattr(settings, "DODO_ENVIRONMENT", "test_mode")
    monkeypatch.setattr(settings, "DODO_WEBHOOK_SECRET", "")
    monkeypatch.setattr(settings, "DODO_LIVE_WEBHOOK_SECRET", "")
    monkeypatch.setattr(settings, "DODO_WEBHOOK_KEY", "")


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
async def test_cancel_keeps_access_until_end(monkeypatch):
    monkeypatch.setattr(settings, "BILLING_ENABLED", True)
    monkeypatch.setattr(settings, "DODO_API_KEY", "test-key")
    user = User(id=uuid.uuid4(), email="member@example.com", name="Member", plan="pro")
    sub = Subscription(user_id=user.id, plan="pro", status="active", dodo_subscription_id="sub_test", current_period_end=datetime.now(timezone.utc)+timedelta(days=1))
    class Subscriptions:
        async def update(self, subscription_id, **kwargs):
            assert subscription_id == "sub_test"
            assert kwargs["cancel_at_next_billing_date"] is True
    monkeypatch.setattr(billing, "_client", lambda: SimpleNamespace(subscriptions=Subscriptions()))
    result = await billing.cancel(user, FakeDB(user=user, subscription=sub))
    assert result["plan"] == "pro"
    assert result["status"] == "canceled"
    assert result["cancel_at_period_end"] is True


@pytest.mark.asyncio
async def test_stale_webhook_rejected_without_mutation(monkeypatch):
    secret = "whsec_" + "dGVzdC1zZWNyZXQ"
    monkeypatch.setattr(settings, "DODO_WEBHOOK_KEY", secret)
    body = b'{"type":"subscription.active"}'
    stamp = datetime.now(timezone.utc)-timedelta(minutes=6)
    signature = Webhook(secret).sign("old", stamp, body)
    db = FakeDB()
    with pytest.raises(HTTPException) as err:
        await billing.webhook(FakeRequest(body, {"webhook-id":"old", "webhook-timestamp":str(int(stamp.timestamp())), "webhook-signature":signature}), db)
    assert err.value.status_code == 400
    assert not db.added


@pytest.mark.asyncio
@pytest.mark.parametrize("event,status", [("subscription.cancelled","canceled"),("subscription.expired","expired"),("subscription.on_hold","past_due"),("subscription.renewed","active")])
async def test_subscription_lifecycle_webhooks(monkeypatch,event,status):
    secret = "whsec_" + "dGVzdC1zZWNyZXQ"
    monkeypatch.setattr(settings, "DODO_WEBHOOK_KEY", secret)
    user = User(id=uuid.uuid4(), email="member@example.com", name="Member", plan="pro")
    sub = Subscription(user_id=user.id, plan="pro", status="active", dodo_subscription_id="sub_test", current_period_end=datetime.now(timezone.utc)+timedelta(days=1))
    db = FakeDB(user=user, subscription=sub)
    await billing.webhook(signed_request({"type":event,"data":{"subscription_id":"sub_test"}},secret),db)
    assert sub.status == status
    assert user.plan == ("pro" if status in {"active","canceled"} else "free")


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


@pytest.mark.asyncio
async def test_webhook_secret_environment_alias(monkeypatch):
    secret = "whsec_" + "dGVzdC1zZWNyZXQ"
    monkeypatch.setattr(settings, "DODO_WEBHOOK_KEY", "")
    monkeypatch.setenv("DODO_WEBHOOK_SECRET", secret)
    from app.config import Settings
    monkeypatch.setattr(billing, "settings", Settings())
    db = FakeDB()
    assert await billing.webhook(signed_request({"type":"test.event","data":{}},secret), db) == {"ok":True}
    assert len(db.added) == 1


@pytest.mark.parametrize("environment,secret,legacy,live,name,value", [
    ("test_mode", "test-secret", "legacy", "live-secret", "DODO_WEBHOOK_SECRET", "test-secret"),
    ("test_mode", "", "legacy", "live-secret", "DODO_WEBHOOK_KEY", "legacy"),
    ("live_mode", "test-secret", "legacy", "live-secret", "DODO_LIVE_WEBHOOK_SECRET", "live-secret"),
    ("live_mode", "test-secret", "legacy", "", "DODO_LIVE_WEBHOOK_SECRET", ""),
])
def test_signing_configuration_and_name_only_log(monkeypatch, caplog, environment, secret, legacy, live, name, value):
    from app.config import Settings
    config = Settings(DODO_ENVIRONMENT=environment, DODO_WEBHOOK_SECRET=secret,
                      DODO_WEBHOOK_KEY=legacy, DODO_LIVE_WEBHOOK_SECRET=live)
    assert config.dodo_webhook_secret_name == name
    assert config.dodo_webhook_secret == value
    monkeypatch.setattr(billing, "settings", config)
    with caplog.at_level("WARNING", logger=billing.__name__):
        billing.log_billing_configuration()
    assert caplog.records[-1].levelname == "WARNING"
    assert caplog.records[-1].getMessage() == f"Dodo webhook signing variable={name}"


@pytest.mark.asyncio
@pytest.mark.parametrize("live_secret", ["", "whsec_bGl2ZS1zZWNyZXQ="])
async def test_live_rejects_test_signed_webhook_without_mutation(monkeypatch, live_secret):
    monkeypatch.setattr(settings, "DODO_ENVIRONMENT", "live_mode")
    monkeypatch.setattr(settings, "DODO_WEBHOOK_SECRET", "whsec_dGVzdC1zZWNyZXQ")
    monkeypatch.setattr(settings, "DODO_LIVE_WEBHOOK_SECRET", live_secret)
    db = FakeDB()
    with pytest.raises(HTTPException) as error:
        await billing.webhook(signed_request({"type": "subscription.active"}), db)
    assert error.value.status_code == 400
    assert not db.added


@pytest.mark.asyncio
async def test_live_accepts_live_signature(monkeypatch):
    secret = "whsec_bGl2ZS1zZWNyZXQ="
    monkeypatch.setattr(settings, "DODO_ENVIRONMENT", "live_mode")
    monkeypatch.setattr(settings, "DODO_LIVE_WEBHOOK_SECRET", secret)
    assert await billing.webhook(signed_request({"type": "test.event"}, secret), FakeDB()) == {"ok": True}


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["checkout", "cancel"])
@pytest.mark.parametrize("status", [403, 500, 503])
async def test_provider_errors_readable_and_safe(monkeypatch, caplog, operation, status):
    import httpx
    from dodopayments import APIStatusError
    monkeypatch.setattr(settings, "BILLING_ENABLED", True)
    monkeypatch.setattr(settings, "DODO_API_KEY", "private-test-key")
    monkeypatch.setattr(settings, "DODO_PRODUCT_ID", "test-product")
    user = User(id=uuid.uuid4(), email="member@example.test", name="Test", plan="free")
    sub = Subscription(user_id=user.id, plan="pro", status="active", cancel_at_period_end=False,
                       dodo_subscription_id="sub_test", current_period_end=datetime.now(timezone.utc)+timedelta(days=1))
    db = FakeDB(user=user, subscription=sub if operation == "cancel" else None)
    async def fail(*args, **kwargs):
        raise APIStatusError("private-test-key customer@example.test", response=httpx.Response(status, request=httpx.Request("POST", "https://example.test")), body={"code": "PERMISSION_DENIED", "message": "private-test-key"})
    monkeypatch.setattr(billing, "_client", lambda: SimpleNamespace(checkout_sessions=SimpleNamespace(create=fail), subscriptions=SimpleNamespace(update=fail)))
    with caplog.at_level("WARNING"), pytest.raises(HTTPException) as error:
        await getattr(billing, operation)(user, db)
    assert error.value.status_code == 502
    assert error.value.detail["code"] == f"billing_{operation}_unavailable"
    assert "contact support" in error.value.detail["message"]
    assert f"status={status} code=PERMISSION_DENIED" in caplog.text
    assert "private-test-key" not in caplog.text
    assert "customer@example.test" not in caplog.text
    assert sub.status == "active" and not sub.cancel_at_period_end
    assert not db.added


@pytest.mark.parametrize("code", ["private-test-key", "permission\nforged log", {"message": "private-test-key"}, "x" * 100])
def test_provider_log_rejects_unsafe_codes(monkeypatch, caplog, code):
    monkeypatch.setattr(settings, "DODO_API_KEY", "private-test-key")
    exc = RuntimeError("private-test-key")
    exc.code = code
    with caplog.at_level("WARNING"):
        billing._provider_error("cancel", exc)
    assert "status=unknown code=unknown" in caplog.text
    assert "private-test-key" not in caplog.text


@pytest.mark.asyncio
async def test_forged_signature_http_400_without_database_access(monkeypatch):
    import httpx
    from app.main import app
    from app.database import get_db
    monkeypatch.setattr(settings, "DODO_WEBHOOK_SECRET", "whsec_dGVzdC1zZWNyZXQ")
    db = FakeDB()
    async def database():
        yield db
    app.dependency_overrides[get_db] = database
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post("/api/v1/billing/webhook", content=b'{"type":"subscription.active"}', headers={
                "webhook-id": "forged", "webhook-timestamp": str(int(datetime.now(timezone.utc).timestamp())),
                "webhook-signature": "v1,forged",
            })
        assert response.status_code == 400
        assert response.json() == {"error": "invalid_webhook_signature"}
        assert not db.added
    finally:
        app.dependency_overrides.pop(get_db, None)
