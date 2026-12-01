from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import OAuthAccount, User
from app.services.auth_service import grant_signup_credits

STATE_COOKIE_MAX_AGE = 600  # 10 minutes
PENDING_TOKEN_EXPIRE_MINUTES = 15

PROVIDERS = ("github", "google")

# Allowlisted relay targets (see oauth-relay on Vercel). The relay only
# forwards to these exact provider URLs and only with X-Relay-Key.
_RELAY_TARGETS = {
    "https://github.com/login/oauth/access_token": "github-token",
    "https://api.github.com/user": "github-user",
    "https://api.github.com/user/emails": "github-emails",
    "https://oauth2.googleapis.com/token": "google-token",
    "https://openidconnect.googleapis.com/v1/userinfo": "google-userinfo",
}


def _relay_enabled() -> bool:
    return bool(settings.OAUTH_RELAY_URL and settings.OAUTH_RELAY_KEY)


async def _provider_request(
    client: httpx.AsyncClient,
    *,
    method: str,
    url: str,
    headers: dict | None = None,
    json: dict | None = None,
    data: dict | None = None,
) -> httpx.Response:
    """One provider call, direct or via the Vercel relay.

    Both paths return a plain httpx.Response with the provider's status
    code and body, so callers handle them identically. The relay returns
    {status, body}; a relay-side 401/400/502 raises here as HTTPError.
    No tokens, codes or secrets are logged anywhere in this path.
    """
    if not _relay_enabled():
        return await client.request(method, url, headers=headers, json=json, data=data)
    target = _RELAY_TARGETS.get(url)
    if target is None:
        raise ValueError(f"no relay target for provider URL: {url}")
    payload: dict = {"target": target, "method": method, "headers": headers or {}}
    if json is not None:
        payload["json"] = json
    if data is not None:
        payload["data"] = data
    relay_resp = await client.post(
        settings.OAUTH_RELAY_URL.rstrip("/"),
        headers={
            "X-Relay-Key": settings.OAUTH_RELAY_KEY,
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=30.0,
    )
    relay_resp.raise_for_status()
    envelope = relay_resp.json()
    return httpx.Response(
        status_code=int(envelope.get("status", 502)),
        text=str(envelope.get("body", "")),
        request=httpx.Request(method, url),
    )


@dataclass
class ProviderConfig:
    authorize_url: str
    token_url: str
    client_id: str
    client_secret: str
    redirect_uri: str
    scope: str


def redirect_uri_for(provider: str) -> str:
    base = settings.OAUTH_REDIRECT_BASE.rstrip("/")
    return f"{base}/auth/{provider}/callback"


def get_provider_config(provider: str) -> ProviderConfig | None:
    if provider == "github":
        return ProviderConfig(
            authorize_url="https://github.com/login/oauth/authorize",
            token_url="https://github.com/login/oauth/access_token",
            client_id=settings.GITHUB_CLIENT_ID,
            client_secret=settings.GITHUB_CLIENT_SECRET,
            redirect_uri=redirect_uri_for("github"),
            scope="read:user user:email",
        )
    if provider == "google":
        return ProviderConfig(
            authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
            token_url="https://oauth2.googleapis.com/token",
            client_id=settings.GOOGLE_CLIENT_ID,
            client_secret=settings.GOOGLE_CLIENT_SECRET,
            redirect_uri=redirect_uri_for("google"),
            scope="openid email profile",
        )
    return None


def is_provider_configured(provider: str) -> bool:
    cfg = get_provider_config(provider)
    return bool(cfg and cfg.client_id and cfg.client_secret)


def build_authorize_url(
    cfg: ProviderConfig, *, state: str, code_challenge: str
) -> str:
    params: dict[str, str] = {
        "client_id": cfg.client_id,
        "redirect_uri": cfg.redirect_uri,
        "scope": cfg.scope,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    if cfg.authorize_url.startswith("https://accounts.google.com"):
        params["response_type"] = "code"
    return f"{cfg.authorize_url}?{urlencode(params)}"


def new_pkce_pair() -> tuple[str, str]:
    """Return (code_verifier, S256 code_challenge)."""
    verifier = secrets.token_urlsafe(32)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def sign_state_cookie(payload: dict) -> str:
    data = {
        **payload,
        "type": "oauth_state",
        "exp": datetime.now(timezone.utc) + timedelta(seconds=STATE_COOKIE_MAX_AGE),
    }
    return jwt.encode(data, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def verify_state_cookie(token: str) -> dict | None:
    try:
        payload = jwt.decode(
            token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM]
        )
    except JWTError:
        return None
    if payload.get("type") != "oauth_state":
        return None
    return payload


def states_match(expected: str, provided: str) -> bool:
    return hmac.compare_digest(expected, provided)


def sanitize_next(value: str | None) -> str:
    """Allow only same-site paths, e.g. /profile. Anything else -> /."""
    if not value or not value.startswith("/") or value.startswith("//"):
        return "/"
    if "://" in value or "\\" in value:
        return "/"
    return value


@dataclass
class OAuthIdentity:
    provider_user_id: str
    email: str | None
    email_verified: bool
    name: str | None
    avatar_url: str | None


async def exchange_code_and_fetch_identity(
    cfg: ProviderConfig,
    provider: str,
    *,
    code: str,
    code_verifier: str,
) -> OAuthIdentity:
    """Exchange the code server-side and fetch the profile.

    Provider access/refresh tokens are used only inside this call
    and discarded afterwards; they are never stored. All provider
    calls go through _provider_request, which uses the Vercel relay
    when OAUTH_RELAY_URL + OAUTH_RELAY_KEY are set, and calls the
    providers directly otherwise.
    """
    # trust_env=False: never let stray proxy env vars (e.g. a malformed
    # no_proxy entry) break client construction.
    async with httpx.AsyncClient(timeout=15.0, trust_env=False) as client:
        if provider == "github":
            token_resp = await _provider_request(
                client,
                method="POST",
                url=cfg.token_url,
                headers={"Accept": "application/json"},
                json={
                    "client_id": cfg.client_id,
                    "client_secret": cfg.client_secret,
                    "code": code,
                    "redirect_uri": cfg.redirect_uri,
                    "code_verifier": code_verifier,
                },
            )
            token_resp.raise_for_status()
            token_data = token_resp.json()
            access_token = token_data.get("access_token")
            if not access_token:
                raise ValueError("GitHub did not return an access token")
            headers = {"Authorization": f"Bearer {access_token}"}
            user_resp = await _provider_request(
                client,
                method="GET",
                url="https://api.github.com/user",
                headers=headers,
            )
            user_resp.raise_for_status()
            profile = user_resp.json()
            emails_resp = await _provider_request(
                client,
                method="GET",
                url="https://api.github.com/user/emails",
                headers=headers,
            )
            emails_resp.raise_for_status()
            emails = emails_resp.json() or []
            verified_email: str | None = None
            for item in emails:
                if item.get("primary") and item.get("verified"):
                    verified_email = item.get("email")
                    break
            if verified_email is None:
                for item in emails:
                    if item.get("verified"):
                        verified_email = item.get("email")
                        break
            return OAuthIdentity(
                provider_user_id=str(profile["id"]),
                email=verified_email,
                email_verified=verified_email is not None,
                name=profile.get("name") or profile.get("login"),
                avatar_url=profile.get("avatar_url"),
            )

        # Google: authorization-code flow, identity via userinfo.
        token_resp = await _provider_request(
            client,
            method="POST",
            url=cfg.token_url,
            data={
                "code": code,
                "client_id": cfg.client_id,
                "client_secret": cfg.client_secret,
                "redirect_uri": cfg.redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": code_verifier,
            },
        )
        token_resp.raise_for_status()
        token_data = token_resp.json()
        access_token = token_data.get("access_token")
        if not access_token:
            raise ValueError("Google did not return an access token")
        userinfo_resp = await _provider_request(
            client,
            method="GET",
            url="https://openidconnect.googleapis.com/v1/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        userinfo_resp.raise_for_status()
        info = userinfo_resp.json()
        email = info.get("email")
        email_verified = info.get("email_verified") is True
        return OAuthIdentity(
            provider_user_id=str(info["sub"]),
            email=email if email_verified else email,
            email_verified=email_verified,
            name=info.get("name"),
            avatar_url=info.get("picture"),
        )


def create_pending_token(identity: OAuthIdentity, provider: str) -> str:
    payload = {
        "type": "oauth_pending",
        "provider": provider,
        "provider_user_id": identity.provider_user_id,
        "email": identity.email,
        "name": identity.name,
        "avatar_url": identity.avatar_url,
        "exp": datetime.now(timezone.utc)
        + timedelta(minutes=PENDING_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(
        payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )


def decode_pending_token(token: str) -> dict | None:
    try:
        payload = jwt.decode(
            token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM]
        )
    except JWTError:
        return None
    if payload.get("type") != "oauth_pending":
        return None
    if not payload.get("provider") or not payload.get("provider_user_id"):
        return None
    return payload


async def find_account(
    db: AsyncSession, *, provider: str, provider_user_id: str
) -> OAuthAccount | None:
    result = await db.execute(
        select(OAuthAccount).where(
            OAuthAccount.provider == provider,
            OAuthAccount.provider_user_id == provider_user_id,
        )
    )
    return result.scalar_one_or_none()


async def find_user_by_email(db: AsyncSession, *, email: str) -> User | None:
    result = await db.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def get_linked_accounts(db: AsyncSession, *, user_id: uuid.UUID) -> list[OAuthAccount]:
    result = await db.execute(
        select(OAuthAccount)
        .where(OAuthAccount.user_id == user_id)
        .order_by(OAuthAccount.created_at)
    )
    return list(result.scalars().all())


def create_account_for_user(
    db: AsyncSession, *, user: User, provider: str, identity: OAuthIdentity
) -> OAuthAccount:
    account = OAuthAccount(
        user_id=user.id,
        provider=provider,
        provider_user_id=identity.provider_user_id,
        email=identity.email,
        name=identity.name,
        avatar_url=identity.avatar_url,
    )
    db.add(account)
    return account


async def create_user_for_identity(
    db: AsyncSession, *, email: str, identity: OAuthIdentity
) -> User:
    user = User(
        email=email,
        name=identity.name or email.split("@")[0],
        avatar_url=identity.avatar_url,
    )
    db.add(user)
    await db.flush()
    grant_signup_credits(db, user)
    await db.flush()
    return user


def fill_missing_avatar(user: User, identity: OAuthIdentity) -> None:
    if not user.avatar_url and identity.avatar_url:
        user.avatar_url = identity.avatar_url
