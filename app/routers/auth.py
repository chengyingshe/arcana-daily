from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models import User
from app.schemas.auth import (
    AdminLoginRequest,
    AuthResponse,
    ChangePasswordRequest,
    EmailPasswordLoginRequest,
    RefreshTokenRequest,
    ResetPasswordRequest,
    SendCodeRequest,
    UpdateProfileRequest,
    UserOut,
    VerifyCodeRequest,
)
from app.services.auth_service import (
    authenticate_admin,
    authenticate_user,
    change_password,
    create_access_token,
    create_refresh_token,
    reset_password,
    update_user_profile,
    upsert_user_by_email,
    validate_refresh_token,
)
from app.services.email_service import send_verification_code, verify_code

router = APIRouter(prefix="/auth", tags=["auth"])


def user_to_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        name=user.name,
        avatar_url=user.avatar_url,
        is_active=user.is_active,
        credits=user.credits,
        credits_enabled=settings.CREDITS_ENABLED,
        role=user.role,
        has_password=bool(user.password_hash),
        must_change_password=user.must_change_password,
        leaderboard_public=user.leaderboard_public,
        created_at=user.created_at,
    )


def _auth_response(user: User) -> AuthResponse:
    return AuthResponse(
        access_token=create_access_token(user.id),
        refresh_token=create_refresh_token(user.id),
        user=user_to_out(user),
    )


@router.post("/send-code")
async def send_code(body: SendCodeRequest):
    try:
        await send_verification_code(body.email)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(e),
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to send verification code",
        )
    return {"message": "Verification code sent"}


@router.post("/verify-code", response_model=AuthResponse)
async def verify_and_login(
    body: VerifyCodeRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if not await verify_code(body.email, body.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification code",
        )

    user = await upsert_user_by_email(db, email=body.email)
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="账号已被封禁，无法登录",
        )
    return _auth_response(user)


@router.post("/admin-login", response_model=AuthResponse)
async def admin_login(
    body: AdminLoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    user = await authenticate_admin(db, username=body.username, password=body.password)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误",
        )
    return _auth_response(user)


@router.post("/email-login", response_model=AuthResponse)
async def email_login(
    body: EmailPasswordLoginRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    user = await authenticate_user(db, email=body.email, password=body.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="邮箱或密码错误",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="账号已被封禁，无法登录",
        )
    return _auth_response(user)


@router.post("/refresh", response_model=AuthResponse)
async def refresh_token(
    body: RefreshTokenRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    from sqlalchemy import select

    user_id = validate_refresh_token(body.refresh_token)
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        )
    return _auth_response(user)


@router.post("/logout")
async def logout(
    user: Annotated[User, Depends(get_current_user)],
):
    # Stateless JWT: nothing to revoke server-side. The frontend
    # discards its tokens; this endpoint exists for symmetry.
    return {"message": "Logged out"}


@router.get("/me", response_model=UserOut)
async def me(user: Annotated[User, Depends(get_current_user)]):
    return user_to_out(user)


@router.put("/profile", response_model=UserOut)
async def update_profile(
    body: UpdateProfileRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        updated = await update_user_profile(
            db, user_id=user.id, name=body.name, avatar_url=body.avatar_url,
            leaderboard_public=body.leaderboard_public
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    return user_to_out(updated)


@router.post("/change-password")
async def change_password_endpoint(
    body: ChangePasswordRequest,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        await change_password(
            db,
            user_id=user.id,
            old_password=body.old_password,
            new_password=body.new_password,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    return {"message": "Password changed successfully"}


@router.post("/reset-password")
async def reset_password_endpoint(
    body: ResetPasswordRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if not await verify_code(body.email, body.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="验证码无效或已过期",
        )

    try:
        await reset_password(db, email=body.email, new_password=body.new_password)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    return {"message": "Password reset successfully"}
