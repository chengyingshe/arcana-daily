from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.schemas.auth import UserOut


class OAuthCallbackRequest(BaseModel):
    code: str = Field(..., min_length=1)
    state: str = Field(..., min_length=1)


class OAuthBindEmailRequest(BaseModel):
    pending_token: str = Field(..., min_length=1)
    email: EmailStr
    code: str = Field(..., min_length=6, max_length=6, pattern=r"^\d{6}$")


class OAuthCallbackData(BaseModel):
    """Result of POST /auth/oauth/{provider}/callback.

    Either a normal login (access_token + user) or a pending
    email-binding step (needs_email_binding + pending_token).
    """

    needs_email_binding: bool = False
    pending_token: str | None = None
    provider: str | None = None
    suggested_email: str | None = None
    next: str = "/"
    access_token: str | None = None
    refresh_token: str | None = None
    token_type: str = "bearer"
    user: UserOut | None = None


class LinkedAccountOut(BaseModel):
    provider: str
    email: str | None = None
    name: str | None = None
    avatar_url: str | None = None
    created_at: datetime | None = None

    model_config = {"from_attributes": True}
