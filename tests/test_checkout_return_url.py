"""Checkout return/cancel URLs are fixed site URLs; there is no
environment override for them."""
import os
os.environ.setdefault("DATA_DIR", "/tmp/tarot-test-data")
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.config import settings
from app.routers import billing


@pytest.mark.asyncio
async def test_checkout_uses_fixed_return_and_cancel_urls(monkeypatch):
    monkeypatch.setattr(settings, "BILLING_ENABLED", True)
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "sk_test_dummy")
    monkeypatch.setattr(settings, "STRIPE_PRICE_ID", "price_test_pro")
    monkeypatch.setattr(billing, "user_is_pro", AsyncMock(return_value=False))
    calls = {}

    def create(**kwargs):
        calls.update(kwargs)
        return SimpleNamespace(url="https://checkout.test/session")

    fake = SimpleNamespace(
        api_key=None,
        checkout=SimpleNamespace(Session=SimpleNamespace(create=create)),
        Subscription=SimpleNamespace(modify=lambda sid, **kw: {}),
        Webhook=billing.stripe.Webhook,
    )
    monkeypatch.setattr(billing, "stripe", fake)
    user = SimpleNamespace(id=uuid.uuid4(), email="fixture@example.invalid", name="Fixture")
    assert await billing.checkout(user, AsyncMock()) == {"checkout_url": "https://checkout.test/session"}
    assert calls["success_url"] == "https://tarot.maxime-she.site/billing/return"
    assert calls["cancel_url"] == "https://tarot.maxime-she.site/profile#plan"
