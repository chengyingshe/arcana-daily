from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any
from urllib.parse import urlsplit

from dodopayments import AsyncDodoPayments
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from standardwebhooks import Webhook
from standardwebhooks.webhooks import EmptyWebhookSecretError, WebhookVerificationError

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user, get_current_user_optional
from app.models import BillingIntent, Subscription, User, WebhookEvent
from app.services.billing_service import get_subscription, subscription_is_pro, sync_user_plan, usage_limits, user_is_pro

log = logging.getLogger(__name__)
router = APIRouter(prefix="/billing", tags=["billing"])
RETURN_URL = "https://tarot.maxime-she.site/billing/return"


def _checkout_return_url() -> str:
    override = settings.DODO_TEST_RETURN_URL
    if not override:
        return RETURN_URL
    try:
        url = urlsplit(override)
        valid = (settings.DODO_ENVIRONMENT == "test_mode" and url.scheme == "https"
                 and bool(url.hostname) and url.hostname != urlsplit(RETURN_URL).hostname
                 and not url.username and not url.password and url.path == "/billing/return"
                 and not url.query and not url.fragment)
    except ValueError:
        valid = False
    if not valid:
        raise HTTPException(503, {"detail": "billing_unavailable"})
    return override


class IntentIn(BaseModel):
    device_id: str | None = Field(default=None, min_length=4, max_length=128)


def log_billing_configuration() -> None:
    # Never log credential values, including when configuration is incomplete.
    # WARNING remains visible under Uvicorn's default application logger level.
    log.warning("Dodo webhook signing variable=%s", settings.dodo_webhook_secret_name)


def _provider_error(operation: str, exc: Exception) -> HTTPException:
    status = getattr(exc, "status_code", None)
    status = status if type(status) is int and 100 <= status <= 599 else "unknown"
    body = getattr(exc, "body", None)
    code = getattr(exc, "code", None)
    if not code and isinstance(body, dict):
        nested = body.get("error")
        code = body.get("code") or (nested.get("code") if isinstance(nested, dict) else None)
    # Provider bodies/messages may contain credentials or customer data. Log only
    # bounded machine codes, never exception strings, response bodies or traces.
    secrets = (settings.DODO_API_KEY, settings.DODO_WEBHOOK_SECRET,
               settings.DODO_WEBHOOK_KEY, settings.DODO_LIVE_WEBHOOK_SECRET)
    if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,63}", code) or any(secret and secret in code for secret in secrets):
        code = "unknown"
    log.warning("Dodo %s failed status=%s code=%s", operation, status, code)
    message = {
        "cancel": "Unable to cancel right now. Please try again later or contact support.",
        "checkout": "Unable to start checkout right now. Please try again later or contact support.",
    }[operation]
    return HTTPException(502, {"code": f"billing_{operation}_unavailable", "message": message})


def _client() -> AsyncDodoPayments:
    environment = settings.DODO_ENVIRONMENT if settings.DODO_ENVIRONMENT in {"test_mode", "live_mode"} else "test_mode"
    return AsyncDodoPayments(bearer_token=settings.DODO_API_KEY, environment=environment)


def _status_payload(subscription: Subscription | None) -> dict[str, Any]:
    return {
        "billing_enabled": settings.BILLING_ENABLED,
        "plan": "pro" if subscription_is_pro(subscription) else "free",
        "status": subscription.status if subscription else None,
        "current_period_end": subscription.current_period_end.isoformat() if subscription and subscription.current_period_end else None,
        "cancel_at_period_end": bool(subscription and subscription.cancel_at_period_end),
    }


def _parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _first(data: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value: Any = data
        for part in key.split("."):
            if not isinstance(value, dict):
                value = None
                break
            value = value.get(part)
        if value not in (None, ""):
            return value
    return None


def _event_fields(payload: dict[str, Any]) -> dict[str, Any]:
    data = _dict(payload.get("data"))
    subscription = _dict(data.get("subscription"))
    customer = _dict(data.get("customer"))
    payment = _dict(data.get("payment"))
    metadata = _dict(_first(data, "metadata", "subscription.metadata", "payment.metadata"))
    service_periods = data.get("service_periods") if isinstance(data.get("service_periods"), list) else []
    first_period = _dict(service_periods[0]) if service_periods else {}
    subscription_ids = data.get("subscription_ids") if isinstance(data.get("subscription_ids"), list) else []
    customer_metadata = _dict(_first(data, "customer.metadata", "subscription.customer.metadata"))
    return {
        "data": data,
        "subscription_id": _first(data, "subscription_id", "subscription.subscription_id", "subscription.id", "id") or (subscription_ids[0] if subscription_ids else None),
        "customer_id": _first(data, "customer_id", "customer.customer_id", "customer.id", "subscription.customer_id"),
        "email": _first(data, "customer.email", "email", "subscription.customer.email", "payment.customer.email"),
        "user_id": metadata.get("user_id") or customer_metadata.get("user_id"),
        "period_end": _parse_datetime(_first(data, "next_billing_date", "subscription.next_billing_date", "current_period_end", "subscription.current_period_end") or first_period.get("ends_at")),
    }


async def _find_user(db: AsyncSession, fields: dict[str, Any]) -> User | None:
    if fields.get("subscription_id"):
        sub = (await db.execute(select(Subscription).where(Subscription.dodo_subscription_id == str(fields["subscription_id"])))).scalar_one_or_none()
        if sub:
            return await db.get(User, sub.user_id)
    raw_user_id = fields.get("user_id")
    if raw_user_id:
        try:
            user = await db.get(User, uuid.UUID(str(raw_user_id)))
            if user:
                return user
        except ValueError:
            pass
    customer_id = fields.get("customer_id")
    if customer_id:
        sub = (await db.execute(select(Subscription).where(Subscription.dodo_customer_id == str(customer_id)))).scalar_one_or_none()
        if sub:
            return await db.get(User, sub.user_id)
    email = fields.get("email")
    if email:
        return (await db.execute(select(User).where(User.email == str(email).lower()))).scalar_one_or_none()
    return None


@router.get("/public-config")
async def public_config():
    environment = settings.DODO_ENVIRONMENT if settings.DODO_ENVIRONMENT in {"test_mode", "live_mode"} else "test_mode"
    return {"billing_enabled": settings.BILLING_ENABLED, "environment": environment, "price_usd": 9.99,
            "free_spread_daily_limit": settings.FREE_SPREAD_DAILY_LIMIT}


@router.get("/status")
async def billing_status(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    payload = _status_payload(await get_subscription(db, user.id))
    return {**payload, **await usage_limits(db, user)}


@router.get("/limits")
async def billing_limits(user: Annotated[User, Depends(get_current_user)], db: Annotated[AsyncSession, Depends(get_db)]):
    return await usage_limits(db, user)


@router.post("/checkout")
async def checkout(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if not settings.BILLING_ENABLED or not settings.DODO_API_KEY or not settings.DODO_PRODUCT_ID:
        raise HTTPException(503, {"detail": "billing_unavailable"})
    if await user_is_pro(db, user):
        raise HTTPException(409, "already_pro")
    return_url = _checkout_return_url()
    try:
        client = _client()
        response = await client.checkout_sessions.create(
            product_cart=[{"product_id": settings.DODO_PRODUCT_ID, "quantity": 1}],
            customer={"email": user.email, "name": user.name},
            metadata={"user_id": str(user.id)},
            return_url=return_url,
        )
        if not response.checkout_url:
            raise RuntimeError("checkout URL missing")
        return {"checkout_url": response.checkout_url}
    except Exception as exc:
        raise _provider_error("checkout", exc) from None


@router.post("/cancel")
async def cancel(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    subscription = await get_subscription(db, user.id)
    if not subscription or not subscription.dodo_subscription_id or not subscription_is_pro(subscription):
        raise HTTPException(404, "active_subscription_not_found")
    if not settings.BILLING_ENABLED or not settings.DODO_API_KEY:
        raise HTTPException(503, "billing_unavailable")
    try:
        client = _client()
        await client.subscriptions.update(
            subscription.dodo_subscription_id,
            cancel_at_next_billing_date=True,
            cancel_reason="cancelled_by_customer",
        )
    except Exception as exc:
        raise _provider_error("cancel", exc) from None
    subscription.cancel_at_period_end = True
    subscription.status = "canceled"
    await sync_user_plan(db, user, subscription)
    return _status_payload(subscription)


@router.post("/intent")
async def intent(
    body: IntentIn,
    request: Request,
    user: Annotated[User | None, Depends(get_current_user_optional)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    ip = forwarded or (request.client.host if request.client else "unknown")
    identity = str(user.id) if user else (body.device_id or ip)
    bucket = int(datetime.now(timezone.utc).timestamp()) // 3600
    try:
        redis = Redis.from_url(settings.REDIS_URL, decode_responses=True)
        try:
            count = await redis.incr(f"tarot:billing-intent:{identity}:{bucket}")
            if count == 1:
                await redis.expire(f"tarot:billing-intent:{identity}:{bucket}", 7200)
        finally:
            await redis.aclose()
        if count > 5:
            raise HTTPException(429, "rate_limit_exceeded")
    except HTTPException:
        raise
    except Exception:
        log.warning("billing intent rate limiter unavailable")
        raise HTTPException(503, "rate_limit_unavailable") from None
    db.add(BillingIntent(user_id=user.id if user else None, device_id=body.device_id))
    return {"ok": True}


@router.post("/webhook")
async def webhook(request: Request, db: Annotated[AsyncSession, Depends(get_db)]):
    raw = await request.body()
    try:
        payload = Webhook(settings.dodo_webhook_secret).verify(raw, dict(request.headers))
    except (WebhookVerificationError, EmptyWebhookSecretError, ValueError, TypeError):
        raise HTTPException(400, "invalid_webhook_signature") from None
    webhook_id = request.headers.get("webhook-id")
    if not webhook_id or not isinstance(payload, dict):
        raise HTTPException(400, "invalid_webhook_payload")
    # Serialize duplicate deliveries before checking their receipt, atomically
    # with subscription changes and receipt insertion in the same transaction.
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"webhook:{webhook_id}"})
    if await db.get(WebhookEvent, webhook_id):
        return {"ok": True, "duplicate": True}

    event_type = str(payload.get("type") or payload.get("event_type") or "unknown")
    fields = _event_fields(payload)
    user = await _find_user(db, fields)
    if user:
        await db.execute(select(User.id).where(User.id == user.id).with_for_update())
    subscription = await get_subscription(db, user.id) if user else None
    subscription_events = {
        "subscription.active": "active",
        "subscription.renewed": "active",
        "subscription.cancelled": "canceled",
        "subscription.canceled": "canceled",
        "subscription.past_due": "past_due",
        "subscription.expired": "expired",
        "subscription.on_hold": "past_due",
        "subscription.failed": "past_due",
    }
    if event_type in subscription_events and user:
        if not subscription:
            subscription = Subscription(user_id=user.id, status="pending")
            db.add(subscription)
        subscription.status = subscription_events[event_type]
        subscription.plan = "pro"
        if fields.get("subscription_id"):
            subscription.dodo_subscription_id = str(fields["subscription_id"])
        if fields.get("customer_id"):
            subscription.dodo_customer_id = str(fields["customer_id"])
        if fields.get("period_end"):
            subscription.current_period_end = fields["period_end"]
        if event_type in {"subscription.active", "subscription.renewed"}:
            subscription.cancel_at_period_end = False
        elif event_type in {"subscription.cancelled", "subscription.canceled"}:
            subscription.cancel_at_period_end = True
        await sync_user_plan(db, user, subscription)
    elif event_type == "payment.succeeded" and subscription and fields.get("period_end"):
        subscription.current_period_end = fields["period_end"]
        await sync_user_plan(db, user, subscription)

    db.add(WebhookEvent(webhook_id=webhook_id, event_type=event_type))
    return {"ok": True}
