from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from jose import jwt
from passlib.context import CryptContext
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import CreditTransaction, User

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def create_access_token(user_id: uuid.UUID) -> str:
    expires = datetime.now(timezone.utc) + timedelta(
        minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES
    )
    payload = {
        "sub": str(user_id),
        "exp": expires,
        "type": "access",
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_refresh_token(user_id: uuid.UUID) -> str:
    expires = datetime.now(timezone.utc) + timedelta(
        days=settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS
    )
    payload = {
        "sub": str(user_id),
        "exp": expires,
        "type": "refresh",
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def validate_refresh_token(token: str) -> uuid.UUID | None:
    try:
        payload = jwt.decode(
            token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM]
        )
        if payload.get("type") != "refresh":
            return None
        return uuid.UUID(payload["sub"])
    except Exception:
        return None


def grant_signup_credits(db: AsyncSession, user: User) -> None:
    """Give a newly created user their signup credits + ledger entry."""
    if not settings.CREDITS_ENABLED:
        return
    amount = settings.SIGNUP_CREDITS
    user.credits = amount
    db.add(
        CreditTransaction(
            user_id=user.id,
            amount=amount,
            balance_after=amount,
            kind="signup",
        )
    )


async def backfill_signup_credits(db: AsyncSession) -> int:
    """Grant signup credits once to pre-existing non-admin users missing that ledger row."""
    if not settings.CREDITS_ENABLED:
        return 0
    signup_user_ids = select(CreditTransaction.user_id).where(
        CreditTransaction.kind == "signup"
    )
    result = await db.execute(
        select(User).where(User.role != "admin", User.id.not_in(signup_user_ids))
    )
    users = list(result.scalars().all())
    for user in users:
        user.credits += settings.SIGNUP_CREDITS
        db.add(CreditTransaction(
            user_id=user.id,
            amount=settings.SIGNUP_CREDITS,
            balance_after=user.credits,
            kind="signup",
        ))
    await db.flush()
    return len(users)


async def upsert_user_by_email(
    db: AsyncSession,
    *,
    email: str,
) -> User:
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None:
        user = User(
            email=email,
            name=email.split("@")[0],
        )
        db.add(user)
        await db.flush()
        grant_signup_credits(db, user)
        await db.flush()
    return user


async def authenticate_admin(
    db: AsyncSession, *, username: str, password: str
) -> User | None:
    # Keep all invalid credentials indistinguishable to callers.
    if username not in {settings.ADMIN_USERNAME, settings.ADMIN_EMAIL}:
        return None
    result = await db.execute(
        select(User).where(User.email == settings.ADMIN_EMAIL, User.role == "admin")
    )
    user = result.scalar_one_or_none()
    if user is None or user.password_hash is None or not verify_password(password, user.password_hash):
        return None
    return user


DEFAULT_ADMIN_PASSWORD = "123456789"


def _password_matches(password: str, password_hash: str | None) -> bool:
    if not password_hash:
        return False
    try:
        return verify_password(password, password_hash)
    except Exception:
        return False


async def seed_admin(db: AsyncSession) -> None:
    """Create or reconcile the environment-owned administrator account.

    The default credential remains environment-managed until the administrator
    chooses a password. After that, restarts never overwrite their password.
    """
    result = await db.execute(select(User).where(User.email == settings.ADMIN_EMAIL))
    user = result.scalar_one_or_none()
    using_default = settings.ADMIN_PASSWORD == DEFAULT_ADMIN_PASSWORD
    if user is None:
        user = User(
            email=settings.ADMIN_EMAIL,
            name=settings.ADMIN_USERNAME,
            password_hash=hash_password(settings.ADMIN_PASSWORD),
            role="admin",
            is_active=True,
            must_change_password=using_default,
            credits=0,
        )
        db.add(user)
    else:
        user.role = "admin"
        user.is_active = True
        if user.password_hash is None:
            user.password_hash = hash_password(settings.ADMIN_PASSWORD)
            user.must_change_password = using_default
        elif user.must_change_password and using_default:
            if not _password_matches(DEFAULT_ADMIN_PASSWORD, user.password_hash):
                user.password_hash = hash_password(DEFAULT_ADMIN_PASSWORD)
            user.must_change_password = True
        elif user.must_change_password:
            user.password_hash = hash_password(settings.ADMIN_PASSWORD)
            user.must_change_password = False
        elif using_default and _password_matches(DEFAULT_ADMIN_PASSWORD, user.password_hash):
            # Repair legacy rows that predate the flag but still use the
            # well-known default credential.
            user.must_change_password = True
        # A user-selected password (must_change_password=False and not the
        # default) is intentionally never replaced from the environment.
    await db.flush()


async def authenticate_user(
    db: AsyncSession, *, email: str, password: str
) -> User | None:
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None or user.password_hash is None:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


async def update_user_profile(
    db: AsyncSession, *, user_id: uuid.UUID, name: str, avatar_url: str | None,
    leaderboard_public: bool = True
) -> User:
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise ValueError("User not found")
    user.name = name
    user.avatar_url = avatar_url
    user.leaderboard_public = leaderboard_public
    await db.flush()
    return user


async def change_password(
    db: AsyncSession, *, user_id: uuid.UUID, old_password: str, new_password: str
) -> User:
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise ValueError("User not found")
    if user.password_hash is None or not verify_password(old_password, user.password_hash):
        raise ValueError("Old password is incorrect")
    user.password_hash = hash_password(new_password)
    user.must_change_password = False
    await db.flush()
    return user


async def reset_password(
    db: AsyncSession, *, email: str, new_password: str
) -> User:
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None:
        raise ValueError("User not found")
    user.password_hash = hash_password(new_password)
    user.must_change_password = False
    await db.flush()
    return user
