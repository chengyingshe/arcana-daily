"""OAuth callback tests; database cases require a disposable PostgreSQL URL."""

import os
import uuid
from unittest.mock import AsyncMock

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database import Base, get_db
from app.models import OAuthAccount, User
from app.routers import oauth
from app.services import oauth_service
from app.services.auth_service import create_access_token, validate_refresh_token
from app.services.public_profile import public_nickname


@pytest_asyncio.fixture
async def oauth_client(monkeypatch):
    url = os.getenv("OAUTH_TEST_DATABASE_URL")
    if not url:
        pytest.skip("requires disposable OAUTH_TEST_DATABASE_URL")
    engine = create_async_engine(url, hide_parameters=True)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with engine.connect() as conn:
            transaction = await conn.begin()
            sessions = async_sessionmaker(
                conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
            )

            async def get_test_db():
                async with sessions.begin() as db:
                    yield db

            app = FastAPI()
            app.include_router(oauth.router, prefix="/api/v1")
            app.dependency_overrides[get_db] = get_test_db
            monkeypatch.setattr(oauth_service, "get_provider_config", provider_config)
            monkeypatch.setattr(oauth_service, "_relay_enabled", lambda: False)
            try:
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="https://test"
                ) as client:
                    yield client, sessions
            finally:
                await transaction.rollback()
    finally:
        await engine.dispose()


def provider_config(provider):
    return oauth_service.ProviderConfig(
        f"https://{provider}.example.org/authorize",
        f"https://{provider}.example.org/token",
        str(uuid.uuid4()), str(uuid.uuid4()),
        f"https://test/auth/{provider}/callback", "email",
    )


def mock_provider(monkeypatch, profile, emails=()):
    async def request(client, *, method, url, **kwargs):
        if method == "POST" and url.endswith("/token"):
            payload = {"access_token": uuid.uuid4().hex}
        elif url == "https://api.github.com/user/emails":
            payload = list(emails)
        elif url in ("https://api.github.com/user", "https://openidconnect.googleapis.com/v1/userinfo"):
            payload = profile
        else:
            pytest.fail("Unexpected provider endpoint")
        return httpx.Response(200, json=payload, request=httpx.Request(method, url))

    monkeypatch.setattr(oauth_service, "_provider_request", request)


async def callback(client, provider="google", *, mode="login", headers=None):
    path = f"/api/v1/auth/oauth/{provider}"
    start = await client.get(path, params={"next": "/profile", "mode": mode})
    assert start.status_code == 302
    state = httpx.URL(start.headers["location"]).params["state"]
    return await client.post(
        f"{path}/callback", json={"code": uuid.uuid4().hex, "state": state}, headers=headers
    )


def assert_login(response, user_id):
    assert response.status_code == 200
    body = response.json()
    assert body["needs_email_binding"] is False
    assert body["pending_token"] is None
    assert body["next"] == "/profile"
    assert bool(body["access_token"])
    assert validate_refresh_token(body["refresh_token"]) == user_id
    assert body["user"]["id"] == str(user_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["google", "github"])
async def test_first_oauth_login_creates_verified_user(oauth_client, monkeypatch, provider):
    client, sessions = oauth_client
    avatar = "https://images.example.org/avatar.png"
    if provider == "google":
        mock_provider(monkeypatch, {
            "sub": "first", "email": "NewUser@EXAMPLE.ORG", "email_verified": True,
            "name": "OAuth display name", "picture": avatar,
        })
        expected_name = "OAuth display name"
    else:
        mock_provider(monkeypatch, {"id": "first", "email": "public@example.org", "avatar_url": avatar}, [
            {"email": "secondary@example.org", "verified": True, "primary": False},
            {"email": "NewUser@EXAMPLE.ORG", "verified": True, "primary": True},
        ])
        expected_name = "NewUser"

    response = await callback(client, provider)
    async with sessions() as db:
        user = (await db.scalars(select(User))).one()
        account = (await db.scalars(select(OAuthAccount))).one()
        assert_login(response, user.id)
        assert user.email == "NewUser@example.org"
        assert user.email_verified is True
        assert user.password_hash is None
        assert user.name == expected_name
        assert user.avatar_url == avatar
        assert (account.user_id, account.provider, account.provider_user_id) == (user.id, provider, "first")
        assert public_nickname(user, 1, "zh") == "星尘旅人 #1"


@pytest.mark.asyncio
@pytest.mark.parametrize("active", [True, False])
async def test_verified_email_matching_existing_user(oauth_client, monkeypatch, active):
    client, sessions = oauth_client
    async with sessions.begin() as db:
        user = User(email="Existing@example.org", name="Existing", is_active=active)
        db.add(user)
    mock_provider(monkeypatch, {
        "sub": "existing", "email": "Existing@EXAMPLE.ORG", "email_verified": True,
    })
    response = await callback(client)
    async with sessions() as db:
        assert (await db.scalars(select(User.id))).one() == user.id
        accounts = (await db.scalars(select(OAuthAccount))).all()
        if active:
            assert_login(response, user.id)
            assert [account.user_id for account in accounts] == [user.id]
        else:
            assert response.status_code == 403
            assert not accounts


@pytest.mark.asyncio
@pytest.mark.parametrize("provider, profile, emails, suggested", [
    ("google", {"sub": "fallback", "email": "unverified@example.org", "email_verified": False}, (), "unverified@example.org"),
    ("google", {"sub": "fallback", "email_verified": True}, (), None),
    ("google", {"sub": "fallback", "email": "unverified@example.org", "email_verified": "true"}, (), "unverified@example.org"),
    ("github", {"id": "fallback", "email": "public@example.org"},
     ({"email": "unverified@example.org", "verified": False, "primary": True},), None),
])
async def test_missing_or_unverified_email_requires_binding(oauth_client, monkeypatch, provider, profile, emails, suggested):
    client, sessions = oauth_client
    mock_provider(monkeypatch, profile, emails)
    response = await callback(client, provider)
    assert response.status_code == 200
    body = response.json()
    assert body["needs_email_binding"] is True
    assert bool(body["pending_token"])
    assert body["suggested_email"] == suggested
    assert body["access_token"] is body["refresh_token"] is None
    async with sessions() as db:
        assert not (await db.scalars(select(User.id))).all()
        assert not (await db.scalars(select(OAuthAccount.id))).all()


@pytest.mark.asyncio
async def test_repeat_oauth_login_uses_link_even_if_email_missing(oauth_client, monkeypatch):
    client, sessions = oauth_client
    mock_provider(monkeypatch, {"sub": "repeat", "email": "repeat@example.org", "email_verified": True})
    first = await callback(client)
    assert first.status_code == 200
    user_id = uuid.UUID(first.json()["user"]["id"])
    mock_provider(monkeypatch, {"sub": "repeat"})
    assert_login(await callback(client), user_id)
    async with sessions() as db:
        assert (await db.scalars(select(User.id))).one() == user_id
        assert (await db.scalars(select(OAuthAccount.user_id))).one() == user_id


@pytest.mark.asyncio
async def test_authenticated_link_mode_does_not_create_user(oauth_client, monkeypatch):
    client, sessions = oauth_client
    async with sessions.begin() as db:
        user = User(email="local@example.org", name="Local")
        db.add(user)
    mock_provider(monkeypatch, {"sub": "link", "email": "other@example.org", "email_verified": True})
    result = await callback(client, mode="link", headers={"Authorization": "Bearer " + create_access_token(user.id)})
    assert_login(result, user.id)
    async with sessions() as db:
        assert (await db.scalars(select(User.id))).one() == user.id
        assert (await db.scalars(select(OAuthAccount.user_id))).one() == user.id


@pytest.mark.asyncio
async def test_verified_secondary_github_email_is_fallback(monkeypatch):
    mock_provider(monkeypatch, {"id": "secondary", "email": "public@example.org"}, [
        {"email": "primary@example.org", "verified": False, "primary": True},
        {"email": "secondary@example.org", "verified": True, "primary": False},
    ])
    identity = await oauth_service.exchange_code_and_fetch_identity(
        provider_config("github"), "github", code=uuid.uuid4().hex, code_verifier=uuid.uuid4().hex,
    )
    assert identity.email == "secondary@example.org"
    assert identity.email_verified is True


@pytest.mark.asyncio
async def test_manual_binding_still_creates_user(oauth_client, monkeypatch):
    client, sessions = oauth_client
    mock_provider(monkeypatch, {"sub": "manual"})
    pending = await callback(client)
    assert pending.status_code == 200
    monkeypatch.setattr(oauth, "verify_code", AsyncMock(return_value=True))
    bound = await client.post("/api/v1/auth/oauth/bind-email", json={
        "pending_token": pending.json()["pending_token"],
        "email": "manual@example.org", "code": "123456",
    })
    assert bound.status_code == 200
    async with sessions() as db:
        user = (await db.scalars(select(User))).one()
        assert user.email == "manual@example.org"
        assert user.email_verified is True
        assert (await db.scalars(select(OAuthAccount.user_id))).one() == user.id
