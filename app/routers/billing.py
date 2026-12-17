from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user, get_current_user_optional
from app.models import BillingIntent, Subscription, User, WebhookEvent
from app.services.billing_service import get_subscription, subscription_is_pro, sync_user_plan, usage_limits, user_is_pro

log = logging.getLogger(__name__)
router = APIRouter(prefix="/billing", tags=["billing"])
RETURN_URL = "https://tarot.maxime-she.site/billing/return"
CANCEL_URL = "https://tarot.maxime-she.site/profile#plan"


def _billing_configured() -> bool:
    return bool(settings.STRIPE_SECRET_KEY and settings.STRIPE_PRICE_ID)


def _billing_enabled() -> bool:
    # Without a Stripe secret key and Price id the purchase entry must stay
    # degraded (intent + "coming soon") even if BILLING_ENABLED=true, so a
    # deploy that forgot the keys never exposes a broken checkout.
    return bool(settings.BILLING_ENABLED and _billing_configured())


class IntentIn(BaseModel):
    device_id: str | None = Field(default=None, min_length=4, max_length=128)


def log_billing_configuration() -> None:
    # Never log credential values, including when configuration is incomplete.
    # WARNING remains visible under Uvicorn's default application logger level.
    log.warning(
        "Stripe billing enabled=%s configured=%s environment=%s",
        _billing_enabled(), _billing_configured(), settings.stripe_environment,
    )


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
    secrets = (settings.STRIPE_SECRET_KEY, settings.STRIPE_WEBHOOK_SECRET)
    if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,63}", code) or any(secret and secret in code for secret in secrets):
        code = "unknown"
    log.warning("stripe %s failed status=%s code=%s", operation, status, code)
    message = {
        "cancel": "Unable to cancel right now. Please try again later or contact support.",
        "checkout": "Unable to start checkout right now. Please try again later or contact support.",
    }[operation]
    return HTTPException(502, {"code": f"billing_{operation}_unavailable", "message": message})


def _unavailable() -> HTTPException:
    return HTTPException(503, {"detail": "billing_unavailable",
                               "message": "Billing is not available yet. Please try again later."})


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
        "billing_enabled": _billing_enabled(),
        "plan": "pro" if subscription_is_pro(subscription) else "free",
        "status": subscription.status if subscription else None,
        "current_period_end": subscription.current_period_end.isoformat() if subscription and subscription.current_period_end else None,
        "cancel_at_period_end": bool(subscription and subscription.cancel_at_period_end),
    }


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


@router.get("/public-config")
async def public_config():
    return {"billing_enabled": _billing_enabled(), "provider": "stripe",
            "environment": settings.stripe_environment, "price_usd": 9.99,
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
    if not _billing_enabled():
        raise _unavailable()
    if await user_is_pro(db, user):
        raise HTTPException(409, "already_pro")
    try:
        # Card + Link (user decision 2026-12-17: keep the Bank option).
        # The hosted page Bank option is Instant Bank Payments via Link
        # (US bank account through Link), so link is listed explicitly
        # instead of relying on account-level payment method settings.
        # Alipay/WeChat Pay terms prohibit tarot/fortune-telling services,
        # so those methods must never be enabled for this product.
        session = await asyncio.to_thread(
            _stripe().checkout.Session.create,
            mode="subscription",
            allowed_payment_method_types=["card", "link"],
            # USD only: pricing page quotes USD 9.99; never auto-convert.
            adaptive_pricing={"enabled": False},
            line_items=[{"price": settings.STRIPE_PRICE_ID, "quantity": 1}],
            client_reference_id=str(user.id),
            customer_email=user.email,
            metadata={"user_id": str(user.id)},
            subscription_data={"metadata": {"user_id": str(user.id)}},
            success_url=RETURN_URL,
            cancel_url=CANCEL_URL,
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
    # The frontend cancel flow is an in-site confirmation, so cancel via the
    # API (cancel_at_period_end) instead of redirecting to the Customer
    # Portal; Pro stays active until the current period ends.
    if not settings.BILLING_ENABLED or not settings.STRIPE_SECRET_KEY:
        raise _unavailable()
    subscription = await get_subscription(db, user.id)
    if not subscription or not subscription.stripe_subscription_id or not subscription_is_pro(subscription):
        raise HTTPException(404, "active_subscription_not_found")
    try:
        updated = await asyncio.to_thread(
            _stripe().Subscription.modify,
            subscription.stripe_subscription_id,
            cancel_at_period_end=True,
        )
    except Exception as exc:
        raise _provider_error("cancel", exc) from None
    if hasattr(updated, "to_dict"):
        updated = updated.to_dict()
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


@router.post("/webhook")
async def webhook(request: Request, db: Annotated[AsyncSession, Depends(get_db)]):
    raw = await request.body()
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
    # Receipts are namespaced in webhook_events to avoid id collisions with
    # any legacy provider receipts already stored there.
    receipt_id = f"stripe:{event_id}"
    # Serialize duplicate deliveries before checking their receipt, atomically
    # with subscription changes and receipt insertion in the same transaction.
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

    if user and event_type in {"checkout.session.completed",
                                "checkout.session.async_payment_succeeded"}:
        # Delayed bank payments complete the session unpaid first; only
        # grant Pro once payment actually succeeded.
        if obj.get("payment_status") in {"paid", "no_payment_required"}:
            sub = ensure_subscription()
            if isinstance(obj.get("subscription"), str):
                sub.stripe_subscription_id = obj["subscription"]
            sub.status = "active"
            sub.cancel_at_period_end = False
            await sync_user_plan(db, user, sub)
    elif user and event_type == "checkout.session.async_payment_failed":
        # Delayed payment failed: never grant Pro from this event. Move a
        # not-yet-active subscription to past_due so plan syncs to free;
        # an already-active subscription is left to invoice events.
        sub = ensure_subscription()
        if isinstance(obj.get("subscription"), str):
            sub.stripe_subscription_id = obj["subscription"]
        if sub.status in {"pending", "past_due"}:
            sub.status = "past_due"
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
