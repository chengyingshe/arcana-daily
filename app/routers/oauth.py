from __future__ import annotations

import logging
import secrets
import uuid
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse
from jose import JWTError, jwt
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models import User
from app.routers.auth import _auth_response
from app.schemas.auth import AuthResponse
from app.schemas.oauth import (
    LinkedAccountOut,
    OAuthBindEmailRequest,
    OAuthCallbackData,
    OAuthCallbackRequest,
)
from app.services import oauth_service
from app.services.email_service import verify_code

router = APIRouter(prefix="/auth", tags=["oauth"])

_COOKIE_PATH = "/api/v1/auth/oauth"
_EMAIL_ADDRESS = TypeAdapter(EmailStr)

logger = logging.getLogger(__name__)


def _cookie_name(provider: str) -> str:
    return f"oauth_{provider}"


def _not_configured_response(provider: str) -> JSONResponse:
    name = "GitHub" if provider == "github" else "Google"
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "success": False,
            "error": {
                "code": "OAUTH_NOT_CONFIGURED",
                "detail": f"{name} 登录尚未配置（缺少客户端密钥），请联系管理员",
            },
        },
    )


async def _optional_link_user(request: Request, db: AsyncSession) -> User | None:
    """Decode a Bearer token if present, else None.

    The OAuth start step is a full-page navigation, which cannot
    carry an Authorization header, so link mode authenticates the
    linking user here, at callback time, from the Bearer token on
    this POST (sent by the frontend apiClient). No user id is ever
    trusted from the client: it comes from the signed JWT only.
    """
    auth = request.headers.get("Authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    token = auth[7:].strip()
    try:
        payload = jwt.decode(
            token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM]
        )
        if payload.get("type") != "access":
            return None
        user = await db.get(User, uuid.UUID(str(payload.get("sub"))))
    except (JWTError, ValueError, AttributeError):
        return None
    if user is None:
        return None
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="账号已被封禁，无法登录"
        )
    return user


@router.get("/oauth/linked", response_model=list[LinkedAccountOut])
async def list_linked_accounts(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    accounts = await oauth_service.get_linked_accounts(db, user_id=user.id)
    return [
        LinkedAccountOut(
            provider=a.provider,
            email=a.email,
            name=a.name,
            avatar_url=a.avatar_url,
            created_at=a.created_at,
        )
        for a in accounts
    ]


@router.get("/oauth/{provider}")
async def oauth_start(
    provider: str,
    request: Request,
    mode: str = "login",
    next: str = "/",
):
    if provider not in oauth_service.PROVIDERS:
        raise HTTPException(status_code=404, detail="不支持的登录方式")
    cfg = oauth_service.get_provider_config(provider)
    if cfg is None or not cfg.client_id or not cfg.client_secret:
        return _not_configured_response(provider)
    if mode not in ("login", "link"):
        mode = "login"
    state = secrets.token_urlsafe(32)
    verifier, challenge = oauth_service.new_pkce_pair()
    cookie_payload = {
        "provider": provider,
        "state": state,
        "verifier": verifier,
        "mode": mode,
        "next": oauth_service.sanitize_next(next),
    }
    signed = oauth_service.sign_state_cookie(cookie_payload)
    url = oauth_service.build_authorize_url(cfg, state=state, code_challenge=challenge)
    response = RedirectResponse(url=url, status_code=302)
    response.set_cookie(
        _cookie_name(provider),
        signed,
        max_age=oauth_service.STATE_COOKIE_MAX_AGE,
        httponly=True,
        secure=True,
        samesite="lax",
        path=_COOKIE_PATH,
    )
    return response


@router.post("/oauth/{provider}/callback", response_model=OAuthCallbackData)
async def oauth_callback(
    provider: str,
    body: OAuthCallbackRequest,
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if provider not in oauth_service.PROVIDERS:
        raise HTTPException(status_code=404, detail="不支持的登录方式")
    cfg = oauth_service.get_provider_config(provider)
    if cfg is None or not cfg.client_id or not cfg.client_secret:
        return _not_configured_response(provider)

    raw_cookie = request.cookies.get(_cookie_name(provider))
    state_payload = (
        oauth_service.verify_state_cookie(raw_cookie) if raw_cookie else None
    )
    # Single-use: clear the state cookie whatever happens next.
    response.delete_cookie(_cookie_name(provider), path=_COOKIE_PATH)
    if state_payload is None or state_payload.get("provider") != provider:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="登录状态已过期或无效，请返回登录页重新登录",
        )
    if not oauth_service.states_match(
        str(state_payload.get("state", "")), body.state
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="登录状态校验失败，请返回登录页重新登录",
        )
    verifier = str(state_payload.get("verifier", ""))
    mode = str(state_payload.get("mode", "login"))
    next_path = oauth_service.sanitize_next(state_payload.get("next"))

    try:
        identity = await oauth_service.exchange_code_and_fetch_identity(
            cfg, provider, code=body.code, code_verifier=verifier
        )
    except (httpx.HTTPError, ValueError) as exc:
        # Log provider + error type + provider HTTP status only.
        # Never log tokens, codes or secrets.
        provider_status = None
        if isinstance(exc, httpx.HTTPStatusError) and exc.response is not None:
            provider_status = exc.response.status_code
        logger.warning(
            "oauth exchange failed provider=%s error_type=%s provider_status=%s relay=%s",
            provider,
            type(exc).__name__,
            provider_status,
            oauth_service._relay_enabled(),
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="第三方授权失败，请返回登录页重试",
        )

    # Link mode: the current user is authenticated by the Bearer
    # token on this POST. Without a valid token, fall back to login.
    link_user: User | None = None
    if mode == "link":
        link_user = await _optional_link_user(request, db)

    if link_user is not None:
        existing = await oauth_service.find_account(
            db, provider=provider, provider_user_id=identity.provider_user_id
        )
        if existing is not None and existing.user_id != link_user.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="该第三方账号已绑定到其他用户",
            )
        if existing is None:
            oauth_service.create_account_for_user(
                db, user=link_user, provider=provider, identity=identity
            )
            oauth_service.fill_missing_avatar(link_user, identity)
            await db.flush()
        auth = _auth_response(link_user)
        return OAuthCallbackData(
            next=next_path,
            access_token=auth.access_token,
            refresh_token=auth.refresh_token,
            user=auth.user,
        )

    existing = await oauth_service.find_account(
        db, provider=provider, provider_user_id=identity.provider_user_id
    )
    if existing is not None:
        user = await db.get(User, existing.user_id)
        if user is None or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="账号已被封禁，无法登录"
            )
        auth = _auth_response(user)
        return OAuthCallbackData(
            next=next_path,
            access_token=auth.access_token,
            refresh_token=auth.refresh_token,
            user=auth.user,
        )

    email = None
    if identity.email_verified and identity.email:
        # Use the same EmailStr normalization as email-code registration.
        try:
            email = _EMAIL_ADDRESS.validate_python(identity.email)
        except ValidationError:
            pass

    if email:
        user = await oauth_service.find_user_by_email(db, email=email)
        if user is None:
            user = await oauth_service.create_user_for_identity(
                db, email=email, identity=identity
            )
        elif not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="账号已被封禁，无法登录",
            )
        oauth_service.create_account_for_user(
            db, user=user, provider=provider, identity=identity
        )
        oauth_service.fill_missing_avatar(user, identity)
        await db.flush()
        auth = _auth_response(user)
        return OAuthCallbackData(
            next=next_path,
            access_token=auth.access_token,
            refresh_token=auth.refresh_token,
            user=auth.user,
        )

    # No verified email to identify the user: ask them to bind one.
    pending_token = oauth_service.create_pending_token(identity, provider)
    return OAuthCallbackData(
        needs_email_binding=True,
        pending_token=pending_token,
        provider=provider,
        suggested_email=identity.email,
        next=next_path,
    )


@router.post("/oauth/bind-email", response_model=AuthResponse)
async def oauth_bind_email(
    body: OAuthBindEmailRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    pending = oauth_service.decode_pending_token(body.pending_token)
    if pending is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="绑定链接已过期，请返回登录页重新登录",
        )
    provider = str(pending["provider"])
    provider_user_id = str(pending["provider_user_id"])
    if not await verify_code(body.email, body.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="验证码无效或已过期"
        )

    existing = await oauth_service.find_account(
        db, provider=provider, provider_user_id=provider_user_id
    )
    if existing is not None:
        user = await db.get(User, existing.user_id)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="绑定链接已过期，请返回登录页重新登录",
            )
        if user.email != body.email:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="该第三方账号已绑定到其他用户",
            )
        return _auth_response(user)

    user = await oauth_service.find_user_by_email(db, email=body.email)
    identity = oauth_service.OAuthIdentity(
        provider_user_id=provider_user_id,
        email=body.email,
        email_verified=True,
        name=pending.get("name"),
        avatar_url=pending.get("avatar_url"),
    )
    if user is None:
        user = await oauth_service.create_user_for_identity(
            db, email=body.email, identity=identity
        )
    elif not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="账号已被封禁，无法登录"
        )
    oauth_service.create_account_for_user(
        db, user=user, provider=provider, identity=identity
    )
    oauth_service.fill_missing_avatar(user, identity)
    await db.flush()
    return _auth_response(user)


@router.delete("/oauth/linked/{provider}")
async def unlink_account(
    provider: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if provider not in oauth_service.PROVIDERS:
        raise HTTPException(status_code=404, detail="不支持的登录方式")
    accounts = await oauth_service.get_linked_accounts(db, user_id=user.id)
    target = next((a for a in accounts if a.provider == provider), None)
    if target is None:
        raise HTTPException(status_code=404, detail="未绑定该账号")
    if len(accounts) <= 1 and not user.password_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="这是您唯一的登录方式，请先设置密码或绑定其他账号后再解绑",
        )
    await db.delete(target)
    await db.flush()
    return {"message": "已解绑"}
