from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings
from pydantic import Field

_project_root = Path(__file__).resolve().parents[1]
load_dotenv(_project_root / ".env")


class Settings(BaseSettings):
    # Application
    APP_NAME: str = "Arcana Daily API"
    DEBUG: bool = False
    VERSION: str = "0.1.0"

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/tarot"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"

    # JWT
    JWT_SECRET_KEY: str = "change-me-in-production"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    # SMTP (163)
    SMTP_HOST: str = "smtp.163.com"
    SMTP_PORT: int = 465
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""

    # Sub2API (AI image-edit relay)
    SUB2API_BASE_URL: str = "https://sub2api.chengying-she.top/v1"
    SUB2API_KEY: str = ""

    # OAuth login (GitHub / Google). Client IDs/secrets are set only in
    # the server environment, never in code. Empty defaults: OAuth is
    # unavailable until the server env provides them.
    GITHUB_CLIENT_ID: str = ""
    GITHUB_CLIENT_SECRET: str = ""
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    OAUTH_REDIRECT_BASE: str = "https://tarot.maxime-she.site"

    # OAuth relay (Vercel): the Tencent server cannot reach github.com /
    # oauth2.googleapis.com directly, so provider calls go through this
    # relay when both URL and key are set. Empty key = direct calls.
    OAUTH_RELAY_URL: str = "https://oauth-relay.maxime-she.site/api/relay"
    OAUTH_RELAY_KEY: str = ""

    # CORS
    CORS_ORIGINS: list[str] = [
        "https://tarot.maxime-she.site",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    # Credits
    CREDITS_ENABLED: bool = True
    SIGNUP_CREDITS: int = 10
    CREDITS_PER_SPREAD: int = 1
    CREDITS_PER_DAY_CARD: int = 2
    GUEST_FREE_TRIES: int = 3
    FREE_DAY_CARD_DAILY_LIMIT: int = 1
    # Set to 1 when live payments officially open; keep 3 during validation.
    FREE_SPREAD_DAILY_LIMIT: int = 3
    PRO_DAY_CARD_DAILY_LIMIT: int = 5
    PRO_SPREAD_DAILY_LIMIT: int = 5
    READING_RATE_LIMIT: int = 20
    READING_RATE_WINDOW_SECONDS: int = 600

    # Stripe billing. Credentials and the Price id are environment-only;
    # test mode is decided by the secret key prefix (sk_test_ vs sk_live_).
    # Billing stays degraded (billing_enabled=false) until both the secret
    # key and Price id are configured, even when BILLING_ENABLED=true.
    BILLING_ENABLED: bool = False
    STRIPE_SECRET_KEY: str = Field(default="", repr=False)
    STRIPE_WEBHOOK_SECRET: str = Field(default="", repr=False)
    STRIPE_PRICE_ID: str = ""
    STRIPE_PUBLISHABLE_KEY: str = ""

    @property
    def stripe_environment(self) -> str:
        return "live_mode" if self.STRIPE_SECRET_KEY.startswith("sk_live_") else "test_mode"

    # v2.8 discovery and audit ledger. DISCOVERY_FORCE is test-only and must be false in production.
    DISCOVERY_FORCE: bool = False
    DISCOVERY_DAILY_LIMIT: int = 5
    DRAW_SECRET: str = "dev-change-me"

    # Seeded administrator (production values belong only in the server env)
    ADMIN_USERNAME: str = "admin"
    ADMIN_PASSWORD: str = "123456789"
    ADMIN_EMAIL: str = "maximeshe@163.com"


settings = Settings()
