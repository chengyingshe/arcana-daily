from __future__ import annotations

import logging
import random
import string
from email.mime.text import MIMEText

import aiosmtplib
import redis.asyncio as aioredis

from app.config import settings

logger = logging.getLogger(__name__)


async def get_redis() -> aioredis.Redis:
    return aioredis.from_url(settings.REDIS_URL, decode_responses=True)


def _generate_code(length: int = 6) -> str:
    return "".join(random.choices(string.digits, k=length))


async def send_verification_code(email: str) -> None:
    r = await get_redis()
    try:
        rate_key = f"rate:{email}"
        if await r.exists(rate_key):
            raise ValueError("Verification code sent recently, please wait")

        code = _generate_code()
        code_key = f"verify:{email}"

        await r.setex(code_key, 300, code)  # 5 minutes
        await r.setex(rate_key, 60, "1")  # 60s rate limit

        await _send_email(email, code)
        logger.info("Verification code sent to %s", email)
    finally:
        await r.aclose()


async def verify_code(email: str, code: str) -> bool:
    r = await get_redis()
    try:
        code_key = f"verify:{email}"
        stored = await r.get(code_key)
        if stored is None or stored != code:
            return False
        await r.delete(code_key)
        return True
    finally:
        await r.aclose()


async def _send_email(to: str, code: str) -> None:
    subject = "您的验证码 - Arcana Daily 每日一牌"
    body = f"""
    <div style="max-width:480px;margin:0 auto;padding:24px;font-family:sans-serif;">
        <h2 style="color:#1a1a1a;">Arcana Daily 验证码登录</h2>
        <p style="color:#666;font-size:15px;">您正在登录每日一牌，验证码为：</p>
        <div style="font-size:32px;font-weight:bold;letter-spacing:8px;color:#b4552d;
                    padding:16px 0;text-align:center;">{code}</div>
        <p style="color:#999;font-size:13px;">验证码5分钟内有效，请勿泄露给他人。</p>
    </div>
    """
    message = MIMEText(body, "html", "utf-8")
    message["From"] = settings.SMTP_FROM
    message["To"] = to
    message["Subject"] = subject

    await aiosmtplib.send(
        message,
        hostname=settings.SMTP_HOST,
        port=settings.SMTP_PORT,
        username=settings.SMTP_USER,
        password=settings.SMTP_PASSWORD,
        use_tls=True,
    )
