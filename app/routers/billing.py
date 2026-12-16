from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any
from urllib.parse import urlsplit

import stripe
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
    status = getattr(exc, "http_status", None) or getattr(exc, "status_code", None)
    status = status if type(status) is int and 100 <= status <= 599 else "unknown"
    body = getattr(exc, "body", None)
    code = getattr(exc, "code", None)
    if not code and isinstance(body, dict):
        nested = body.get("error")
        code = body.get("code") or (nested.get("code") if isinstance(nested, dict) else None)
    # Provider bodies/messages may contain credentials or customer data. Log only
    # bounded machine codes, never exception strings, response bodies or traces.
    secrets = (settings.DODO_API_KEY, settings.DODO_WEBHOOK_SECRET,
               settings.DODO_WEBHOOK_KEY, settings.DODO_LIVE_WEBHOOK_SECRET,
               settings.STRIPE_SECRET_KEY, settings.STRIPE_WEBHOOK_SECRET)
    if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,63}", code) or any(secret and secret in code for secret in secrets):
        code = "unknown"
    log.warning("%s %s failed status=%s code=%s", settings.billing_provider, operation, status, code)
    message = {
        "cancel": "Unable to cancel right now. Please try again later or contact support.",
        "checkout": "Unable to start checkout right now. Please try again later or contact support.",
    }[operation]
    return HTTPException(502, {"code": f"billing_{operation}_unavailable", "message": message})


def _client() -> AsyncDodoPayments:
    environment = settings.DODO_ENVIRONMENT if settings.DODO_ENVIRONMENT in {"test_mode", "live_mode"} else "test_mode"
    return AsyncDodoPayments(bearer_token=settings.DODO_API_KEY, environment=environment)


def _stripe():
    """Configured stripe SDK module. Key comes from env only, never logged."""
    stripe.api_key = settings.STRIPE_SECRET_KEY
    return stripe


def _epoch_datetime(value: Any) -> datetime | None:
    if isinstance(value, (int, float)) and value > 0:
        return datetime.fromtimestamp(value, tz=timezone.utc)
    return None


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
    if settings.billing_provider == "stripe":
        environment = settings.stripe_environment
    else:
        environment = settings.DODO_ENVIRONMENT if settings.DODO_ENVIRONMENT in {"test_mode", "live_mode"} else "test_mode"
    return {"billing_enabled": settings.BILLING_ENABLED, "provider": settings.billing_provider,
            "environment": environment, "price_usd": 9.99,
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
    if settings.billing_provider == "stripe":
        return await _stripe_checkout(user, db)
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


async def _stripe_checkout(user: User, db: AsyncSession) -> dict[str, Any]:
    if not settings.BILLING_ENABLED or not settings.STRIPE_SECRET_KEY or not settings.STRIPE_PRICE_ID:
        raise HTTPException(503, {"detail": "billing_unavailable"})
    if await user_is_pro(db, user):
        raise HTTPException(409, "already_pro")
    try:
        # Card only: Alipay/WeChat Pay terms prohibit tarot/fortune-telling
        # services, so those methods must never be enabled for this product.
        session = await asyncio.to_thread(
            _stripe().checkout.Session.create,
            mode="subscription",
            payment_method_types=["card"],
            line_items=[{"price": settings.STRIPE_PRICE_ID, "quantity": 1}],
            client_reference_id=str(user.id),
            customer_email=user.email,
            metadata={"user_id": str(user.id)},
            subscription_data={"metadata": {"user_id": str(user.id)}},
            success_url=RETURN_URL,
            cancel_url="https://tarot.maxime-she.site/profile#plan",
        )
        url = session.get("url") if isinstance(session, dict) else getattr(session, "url", None)
        if not url:
            raise RuntimeError("checkout URL missing")
        return {"checkout_url": url}
    except Exception as exc:
        raise _provider_error("checkout", exc) from None


@router.post("/cancel")
async def cancel(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    subscription = await get_subscription(db, user.id)
    if settings.billing_provider == "stripe":
        return await _stripe_cancel(user, db, subscription)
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


async def _stripe_cancel(user: User, db: AsyncSession, subscription: Subscription | None) -> dict[str, Any]:
    # The frontend cancel flow is an in-site confirmation, so cancel via the
    # API (cancel_at_period_end) instead of redirecting to the Customer
    # Portal; Pro stays active until the current period ends, as with Dodo.
    if not subscription or not subscription.stripe_subscription_id or not subscription_is_pro(subscription):
        raise HTTPException(404, "active_subscription_not_found")
    if not settings.BILLING_ENABLED or not settings.STRIPE_SECRET_KEY:
        raise HTTPException(503, "billing_unavailable")
    try:
        updated = await asyncio.to_thread(
            _stripe().Subscription.modify,
            subscription.stripe_subscription_id,
            cancel_at_period_end=True,
        )
    except Exception as exc:
        raise _provider_error("cancel", exc) from None
    period_end = _stripe_period_end(updated if isinstance(updated, dict) else {})
    if period_end:
        subscription.current_period_end = period_end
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


def _stripe_period_end(obj: dict[str, Any]) -> datetime | None:
    """current_period_end moved from subscription top level to its items in
    newer Stripe API versions; accept both, plus invoice line periods."""
    direct = _epoch_datetime(obj.get("current_period_end"))
    if direct:
        return direct
    for container in (obj.get("items"), obj.get("lines")):
        for item in _dict(container).get("data") or []:
            item = _dict(item)
            end = _epoch_datetime(item.get("current_period_end")) or _epoch_datetime(_dict(item.get("period")).get("end"))
            if end:
                return end
    return None


async def _find_stripe_user(db: AsyncSession, obj: dict[str, Any]) -> User | None:
    metadata = _dict(obj.get("metadata"))
    raw_user_id = metadata.get("user_id") or obj.get("client_reference_id")
    if raw_user_id:
        try:
            user = await db.get(User, uuid.UUID(str(raw_user_id)))
            if user:
                return user
        except ValueError:
            pass
    subscription_id = obj.get("subscription") if isinstance(obj.get("subscription"), str) else None
    if not subscription_id and str(obj.get("object")) == "subscription":
        subscription_id = obj.get("id")
    if subscription_id:
        sub = (await db.execute(select(Subscription).where(
            Subscription.stripe_subscription_id == str(subscription_id)))).scalar_one_or_none()
        if sub:
            return await db.get(User, sub.user_id)
    customer_id = obj.get("customer") if isinstance(obj.get("customer"), str) else None
    if customer_id:
        sub = (await db.execute(select(Subscription).where(
            Subscription.stripe_customer_id == str(customer_id)))).scalar_one_or_none()
        if sub:
            return await db.get(User, sub.user_id)
    email = obj.get("customer_email") or _dict(obj.get("customer_details")).get("email")
    if email:
        return (await db.execute(select(User).where(User.email == str(email).lower()))).scalar_one_or_none()
    return None


_STRIPE_STATUS_MAP = {
    "active": "active",
    "trialing": "active",
    "past_due": "past_due",
    "unpaid": "past_due",
    "incomplete": "pending",
    "incomplete_expired": "expired",
    "canceled": "canceled",
    "paused": "past_due",
}


async def _stripe_webhook(request: Request, db: AsyncSession, raw: bytes) -> dict[str, Any]:
    if not settings.STRIPE_WEBHOOK_SECRET:
        raise HTTPException(400, "invalid_webhook_signature")
    try:
        event = stripe.Webhook.construct_event(
            raw, request.headers.get("stripe-signature", ""), settings.STRIPE_WEBHOOK_SECRET)
    except Exception:
        raise HTTPException(400, "invalid_webhook_signature") from None
    event = event.to_dict() if hasattr(event, "to_dict") else dict(event)
    event_id = str(event.get("id") or "")
    event_type = str(event.get("type") or "unknown")
    if not event_id:
        raise HTTPException(400, "invalid_webhook_payload")
    # Same receipt/dedupe mechanism as Dodo, namespaced to avoid id collisions.
    receipt_id = f"stripe:{event_id}"
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"webhook:{receipt_id}"})
    if await db.get(WebhookEvent, receipt_id):
        return {"ok": True, "duplicate": True}

    obj = _dict(_dict(event.get("data")).get("object"))
    user = await _find_stripe_user(db, obj)
    if user:
        await db.execute(select(User.id).where(User.id == user.id).with_for_update())
    subscription = await get_subscription(db, user.id) if user else None

    def ensure_subscription() -> Subscription:
        nonlocal subscription
        if subscription is None:
            subscription = Subscription(user_id=user.id, status="pending")
            db.add(subscription)
        subscription.plan = "pro"
        customer_id = obj.get("customer") if isinstance(obj.get("customer"), str) else None
        if customer_id:
            subscription.stripe_customer_id = customer_id
        return subscription

    if user and event_type == "checkout.session.completed":
        if obj.get("payment_status") in {"paid", "no_payment_required"}:
            sub = ensure_subscription()
            if isinstance(obj.get("subscription"), str):
                sub.stripe_subscription_id = obj["subscription"]
            sub.status = "active"
            sub.cancel_at_period_end = False
            await sync_user_plan(db, user, sub)
    elif user and event_type in {"customer.subscription.updated", "customer.subscription.deleted"}:
        sub = ensure_subscription()
        if isinstance(obj.get("id"), str):
            sub.stripe_subscription_id = obj["id"]
        if event_type == "customer.subscription.deleted":
            sub.status = "canceled"
            sub.cancel_at_period_end = True
        else:
            sub.status = _STRIPE_STATUS_MAP.get(str(obj.get("status")), sub.status)
            sub.cancel_at_period_end = bool(obj.get("cancel_at_period_end"))
            if sub.cancel_at_period_end and sub.status == "active":
                # Local semantics: canceled but Pro until period end.
                sub.status = "canceled"
        period_end = _stripe_period_end(obj)
        if period_end:
            sub.current_period_end = period_end
        await sync_user_plan(db, user, sub)
    elif user and event_type in {"invoice.paid", "invoice.payment_failed"}:
        sub = ensure_subscription()
        invoice_sub = obj.get("subscription")
        if not isinstance(invoice_sub, str):
            invoice_sub = _dict(_dict(obj.get("parent")).get("subscription_details")).get("subscription")
        if isinstance(invoice_sub, str):
            sub.stripe_subscription_id = invoice_sub
        period_end = _stripe_period_end(obj)
        if period_end:
            sub.current_period_end = period_end
        if event_type == "invoice.paid":
            if sub.status in {"pending", "past_due"}:
                sub.status = "active"
        else:
            sub.status = "past_due"
        await sync_user_plan(db, user, sub)

    db.add(WebhookEvent(webhook_id=receipt_id, event_type=event_type))
    return {"ok": True}


@router.post("/webhook")
async def webhook(request: Request, db: Annotated[AsyncSession, Depends(get_db)]):
    raw = await request.body()
    # Route by signature header so either provider's events keep working
    # regardless of the current BILLING_PROVIDER switch position.
    if request.headers.get("stripe-signature"):
        return await _stripe_webhook(request, db, raw)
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
