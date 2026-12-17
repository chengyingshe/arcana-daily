from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

os.environ.setdefault("DATA_DIR", "/tmp/tarot-test-data")

import pytest
from fastapi import HTTPException

from app.config import settings
from app.models import Subscription, User, WebhookEvent
from app.routers import billing

WEBHOOK_SECRET = "whsec_" + "c3RyaXBlLXRlc3Qtc2VjcmV0"


@pytest.fixture(autouse=True)
def stripe_settings(monkeypatch):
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
    """Subscription lookup is by user (get_subscription) or by provider id
    (webhook user resolution); both resolve against the single stored row."""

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


def signed_stripe_request(payload, secret=WEBHOOK_SECRET):
    body = json.dumps(payload, separators=(",", ":")).encode()
    timestamp = int(time.time())
    signature = hmac.new(
        secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256
    ).hexdigest()
    return FakeRequest(body, {"stripe-signature": f"t={timestamp},v1={signature}"})


def make_user():
    return User(id=uuid.uuid4(), email="member@example.com", name="Member", plan="free")


def fake_stripe(monkeypatch, *, session_url="https://checkout.stripe.test/session",
                modify_result=None, create_error=None, modify_error=None):
    calls = {}

    def create(**kwargs):
        calls["create"] = kwargs
        if create_error:
            raise create_error
        return SimpleNamespace(url=session_url)

    def modify(subscription_id, **kwargs):
        calls["modify"] = (subscription_id, kwargs)
        if modify_error:
            raise modify_error
        return modify_result or {}

    fake = SimpleNamespace(
        api_key=None,
        checkout=SimpleNamespace(Session=SimpleNamespace(create=create)),
        Subscription=SimpleNamespace(modify=modify),
        Webhook=billing.stripe.Webhook,
    )
    monkeypatch.setattr(billing, "stripe", fake)
    return calls


@pytest.mark.asyncio
async def test_public_config_stripe_test_and_live(monkeypatch):
    config = await billing.public_config()
    assert config["provider"] == "stripe"
    assert config["environment"] == "test_mode"
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "sk_live_dummy")
    config = await billing.public_config()
    assert config["environment"] == "live_mode"


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["STRIPE_SECRET_KEY", "STRIPE_PRICE_ID"])
async def test_public_config_degrades_without_stripe_config(monkeypatch, missing):
    # BILLING_ENABLED=true alone must not expose checkout before keys exist.
    monkeypatch.setattr(settings, missing, "")
    config = await billing.public_config()
    assert config["billing_enabled"] is False
    assert config["provider"] == "stripe"
    assert config["price_usd"] == 9.99
    assert billing._status_payload(None)["billing_enabled"] is False


@pytest.mark.asyncio
async def test_status_billing_enabled_matches_public_config(monkeypatch):
    from unittest.mock import AsyncMock
    monkeypatch.setattr(billing, "usage_limits", AsyncMock(return_value={"limits": {}}))
    user = make_user()
    status = await billing.billing_status(user, FakeDB(user=user))
    assert status["billing_enabled"] is True
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "")
    status = await billing.billing_status(user, FakeDB(user=user))
    assert status["billing_enabled"] is False
    assert (await billing.public_config())["billing_enabled"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["STRIPE_SECRET_KEY", "STRIPE_PRICE_ID"])
async def test_checkout_without_stripe_config_is_503_not_500(monkeypatch, missing):
    fake_stripe(monkeypatch)
    monkeypatch.setattr(settings, missing, "")
    with pytest.raises(HTTPException) as error:
        await billing.checkout(make_user(), FakeDB(user=make_user()))
    assert error.value.status_code == 503
    assert error.value.detail["detail"] == "billing_unavailable"
    assert error.value.detail["message"]


@pytest.mark.asyncio
async def test_cancel_without_stripe_key_is_503(monkeypatch):
    fake_stripe(monkeypatch)
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "")
    user = make_user()
    sub = Subscription(user_id=user.id, plan="pro", status="active",
                       stripe_subscription_id="sub_123")
    with pytest.raises(HTTPException) as error:
        await billing.cancel(user, FakeDB(user=user, subscription=sub))
    assert error.value.status_code == 503
    assert sub.status == "active" and not sub.cancel_at_period_end


@pytest.mark.asyncio
async def test_stripe_checkout_session_parameters(monkeypatch):
    calls = fake_stripe(monkeypatch)
    user = make_user()
    response = await billing.checkout(user, FakeDB(user=user))
    assert response == {"checkout_url": "https://checkout.stripe.test/session"}
    params = calls["create"]
    assert params["mode"] == "subscription"
    assert params["allowed_payment_method_types"] == ["card", "link"]
    assert params["adaptive_pricing"] == {"enabled": False}
    assert params["line_items"] == [{"price": "price_test_pro", "quantity": 1}]
    assert params["client_reference_id"] == str(user.id)
    assert params["metadata"] == {"user_id": str(user.id)}
    assert params["subscription_data"]["metadata"] == {"user_id": str(user.id)}
    assert params["customer_email"] == user.email
    assert params["success_url"] == billing.RETURN_URL


@pytest.mark.asyncio
async def test_stripe_checkout_unconfigured_and_already_pro(monkeypatch):
    fake_stripe(monkeypatch)
    user = make_user()
    monkeypatch.setattr(settings, "STRIPE_PRICE_ID", "")
    with pytest.raises(HTTPException) as error:
        await billing.checkout(user, FakeDB(user=user))
    assert error.value.status_code == 503
    monkeypatch.setattr(settings, "STRIPE_PRICE_ID", "price_test_pro")
    sub = Subscription(user_id=user.id, plan="pro", status="active",
                       stripe_subscription_id="sub_123")
    with pytest.raises(HTTPException) as error:
        await billing.checkout(user, FakeDB(user=user, subscription=sub))
    assert error.value.status_code == 409


@pytest.mark.asyncio
async def test_stripe_checkout_provider_error_is_safe(monkeypatch, caplog):
    fake_stripe(monkeypatch, create_error=RuntimeError("sk_test_dummy leaked"))
    user = make_user()
    with caplog.at_level("WARNING"), pytest.raises(HTTPException) as error:
        await billing.checkout(user, FakeDB(user=user))
    assert error.value.status_code == 502
    assert error.value.detail["code"] == "billing_checkout_unavailable"
    assert "sk_test_dummy" not in caplog.text


@pytest.mark.asyncio
async def test_stripe_webhook_checkout_completed_activates_pro():
    user = make_user()
    db = FakeDB(user=user)
    payload = {"id": "evt_checkout", "type": "checkout.session.completed",
               "data": {"object": {
                   "id": "cs_123", "object": "checkout.session",
                   "client_reference_id": str(user.id),
                   "customer": "cus_123", "subscription": "sub_123",
                   "payment_status": "paid",
                   "metadata": {"user_id": str(user.id)},
               }}}
    response = await billing.webhook(signed_stripe_request(payload), db)
    assert response == {"ok": True}
    assert db.subscription.status == "active"
    assert db.subscription.stripe_customer_id == "cus_123"
    assert db.subscription.stripe_subscription_id == "sub_123"
    assert user.plan == "pro"
    event = next(x for x in db.added if isinstance(x, WebhookEvent))
    assert event.webhook_id == "stripe:evt_checkout"
    db.event = event
    duplicate = await billing.webhook(signed_stripe_request(payload), db)
    assert duplicate == {"ok": True, "duplicate": True}


@pytest.mark.asyncio
async def test_stripe_webhook_completed_unpaid_does_not_grant_pro():
    user = make_user()
    db = FakeDB(user=user)
    payload = {"id": "evt_unpaid", "type": "checkout.session.completed",
               "data": {"object": {
                   "id": "cs_unpaid", "object": "checkout.session",
                   "client_reference_id": str(user.id),
                   "customer": "cus_123", "subscription": "sub_123",
                   "payment_status": "unpaid",
                   "metadata": {"user_id": str(user.id)},
               }}}
    response = await billing.webhook(signed_stripe_request(payload), db)
    assert response == {"ok": True}
    assert db.subscription is None
    assert user.plan == "free"


@pytest.mark.asyncio
async def test_stripe_webhook_async_payment_succeeded_activates_pro():
    user = make_user()
    db = FakeDB(user=user)
    payload = {"id": "evt_async_ok",
               "type": "checkout.session.async_payment_succeeded",
               "data": {"object": {
                   "id": "cs_async", "object": "checkout.session",
                   "client_reference_id": str(user.id),
                   "customer": "cus_123", "subscription": "sub_123",
                   "payment_status": "paid",
                   "metadata": {"user_id": str(user.id)},
               }}}
    response = await billing.webhook(signed_stripe_request(payload), db)
    assert response == {"ok": True}
    assert db.subscription.status == "active"
    assert db.subscription.stripe_subscription_id == "sub_123"
    assert user.plan == "pro"


@pytest.mark.asyncio
async def test_stripe_webhook_async_payment_failed_does_not_grant_pro():
    user = make_user()
    db = FakeDB(user=user)
    payload = {"id": "evt_async_fail",
               "type": "checkout.session.async_payment_failed",
               "data": {"object": {
                   "id": "cs_async", "object": "checkout.session",
                   "client_reference_id": str(user.id),
                   "customer": "cus_123", "subscription": "sub_123",
                   "payment_status": "unpaid",
                   "metadata": {"user_id": str(user.id)},
               }}}
    response = await billing.webhook(signed_stripe_request(payload), db)
    assert response == {"ok": True}
    assert db.subscription.status == "past_due"
    assert user.plan == "free"


@pytest.mark.asyncio
async def test_stripe_webhook_invalid_signature():
    request = FakeRequest(b"{}", {"stripe-signature": "t=1,v1=forged"})
    with pytest.raises(HTTPException) as error:
        await billing.webhook(request, FakeDB())
    assert error.value.status_code == 400


@pytest.mark.asyncio
async def test_stripe_subscription_updated_and_deleted():
    user = make_user()
    period_end = datetime.now(timezone.utc) + timedelta(days=30)
    sub = Subscription(user_id=user.id, plan="pro", status="active",
                       stripe_customer_id="cus_123", stripe_subscription_id="sub_123")
    db = FakeDB(user=user, subscription=sub)
    payload = {"id": "evt_upd", "type": "customer.subscription.updated",
               "data": {"object": {
                   "id": "sub_123", "object": "subscription", "customer": "cus_123",
                   "status": "active", "cancel_at_period_end": True,
                   "items": {"data": [{"current_period_end": int(period_end.timestamp())}]},
                   "metadata": {"user_id": str(user.id)},
               }}}
    assert await billing.webhook(signed_stripe_request(payload), db) == {"ok": True}
    assert sub.status == "canceled" and sub.cancel_at_period_end
    assert abs((sub.current_period_end - period_end).total_seconds()) < 2
    assert user.plan == "pro"  # retained until period end

    payload = {"id": "evt_del", "type": "customer.subscription.deleted",
               "data": {"object": {
                   "id": "sub_123", "object": "subscription", "customer": "cus_123",
                   "status": "canceled", "cancel_at_period_end": False,
                   "current_period_end": int((datetime.now(timezone.utc) - timedelta(days=1)).timestamp()),
                   "metadata": {"user_id": str(user.id)},
               }}}
    assert await billing.webhook(signed_stripe_request(payload), db) == {"ok": True}
    assert sub.status == "canceled" and sub.cancel_at_period_end
    assert user.plan == "free"


@pytest.mark.asyncio
async def test_stripe_invoice_paid_renews_and_payment_failed_past_due():
    user = make_user()
    sub = Subscription(user_id=user.id, plan="pro", status="past_due",
                       stripe_customer_id="cus_123", stripe_subscription_id="sub_123")
    db = FakeDB(user=user, subscription=sub)
    period_end = datetime.now(timezone.utc) + timedelta(days=30)
    payload = {"id": "evt_inv_paid", "type": "invoice.paid",
               "data": {"object": {
                   "id": "in_123", "object": "invoice", "customer": "cus_123",
                   "subscription": "sub_123",
                   "lines": {"data": [{"period": {"end": int(period_end.timestamp())}}]},
               }}}
    assert await billing.webhook(signed_stripe_request(payload), db) == {"ok": True}
    assert sub.status == "active"
    assert abs((sub.current_period_end - period_end).total_seconds()) < 2
    assert user.plan == "pro"

    payload = {"id": "evt_inv_fail", "type": "invoice.payment_failed",
               "data": {"object": {
                   "id": "in_124", "object": "invoice", "customer": "cus_123",
                   "subscription": "sub_123", "lines": {"data": []},
               }}}
    assert await billing.webhook(signed_stripe_request(payload), db) == {"ok": True}
    assert sub.status == "past_due"
    assert user.plan == "free"


@pytest.mark.asyncio
async def test_stripe_cancel_at_period_end(monkeypatch):
    period_end = datetime.now(timezone.utc) + timedelta(days=12)
    calls = fake_stripe(monkeypatch, modify_result={
        "id": "sub_123", "cancel_at_period_end": True,
        "current_period_end": int(period_end.timestamp()),
    })
    user = make_user()
    sub = Subscription(user_id=user.id, plan="pro", status="active",
                       stripe_subscription_id="sub_123",
                       current_period_end=datetime.now(timezone.utc) + timedelta(days=1))
    response = await billing.cancel(user, FakeDB(user=user, subscription=sub))
    assert calls["modify"] == ("sub_123", {"cancel_at_period_end": True})
    assert sub.status == "canceled" and sub.cancel_at_period_end
    assert abs((sub.current_period_end - period_end).total_seconds()) < 2
    assert response["plan"] == "pro"  # retained until period end
    assert response["cancel_at_period_end"] is True


@pytest.mark.asyncio
async def test_stripe_cancel_without_stripe_subscription_404(monkeypatch):
    fake_stripe(monkeypatch)
    user = make_user()
    sub = Subscription(user_id=user.id, plan="pro", status="active")
    with pytest.raises(HTTPException) as error:
        await billing.cancel(user, FakeDB(user=user, subscription=sub))
    assert error.value.status_code == 404


from stripe._http_client import HTTPClient as _StripeHTTPClient


class CaptureTransport(_StripeHTTPClient):
    """Stripe SDK mock transport: captures the real HTTP request the SDK
    serializes and returns canned API responses, no network involved."""

    name = "capture"

    def __init__(self):
        super().__init__()
        self.calls = []

    def request(self, method, url, headers, post_data=None, **kwargs):
        self.calls.append((method, url, headers, post_data or ""))
        if url.endswith("/v1/checkout/sessions"):
            body = {"id": "cs_test_1", "object": "checkout.session",
                    "url": "https://checkout.stripe.test/session"}
        else:
            body = {"id": "sub_123", "object": "subscription",
                    "cancel_at_period_end": True, "current_period_end": 1893456000}
        return json.dumps(body), 200, {}


@pytest.fixture
def stripe_transport(monkeypatch):
    transport = CaptureTransport()
    monkeypatch.setattr(billing.stripe, "default_http_client", transport)
    return transport


@pytest.mark.asyncio
async def test_checkout_request_shape_via_sdk_transport(stripe_transport):
    from urllib.parse import parse_qsl
    user = make_user()
    response = await billing.checkout(user, FakeDB(user=user))
    assert response == {"checkout_url": "https://checkout.stripe.test/session"}
    method, url, headers, post_data = stripe_transport.calls[0]
    assert method == "post"
    assert url == "https://api.stripe.com/v1/checkout/sessions"
    assert headers["Authorization"] == "Bearer sk_test_dummy"
    params = dict(parse_qsl(post_data))
    assert params["mode"] == "subscription"
    # Card only: no Alipay/WeChat Pay may ever appear for this product.
    assert params["allowed_payment_method_types[0]"] == "card"
    assert params["allowed_payment_method_types[1]"] == "link"
    assert params["adaptive_pricing[enabled]"] == "false"
    assert params["line_items[0][price]"] == "price_test_pro"
    assert params["line_items[0][quantity]"] == "1"
    assert params["client_reference_id"] == str(user.id)
    assert params["metadata[user_id]"] == str(user.id)
    assert params["subscription_data[metadata][user_id]"] == str(user.id)
    assert params["customer_email"] == user.email
    assert params["success_url"] == billing.RETURN_URL
    assert params["cancel_url"] == billing.CANCEL_URL


@pytest.mark.asyncio
async def test_cancel_request_shape_via_sdk_transport(stripe_transport):
    user = make_user()
    sub = Subscription(user_id=user.id, plan="pro", status="active",
                       stripe_subscription_id="sub_123",
                       current_period_end=datetime.now(timezone.utc) + timedelta(days=1))
    response = await billing.cancel(user, FakeDB(user=user, subscription=sub))
    method, url, headers, post_data = stripe_transport.calls[0]
    assert method == "post"
    assert url == "https://api.stripe.com/v1/subscriptions/sub_123"
    assert post_data == "cancel_at_period_end=true"
    # Period end from the real SDK StripeObject response is applied.
    assert sub.current_period_end == datetime.fromtimestamp(1893456000, tz=timezone.utc)
    assert response["plan"] == "pro" and response["cancel_at_period_end"] is True
