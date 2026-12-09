"""Dependency-light request-time HTML fallback; no content files or JS required.

Import/startup failures and failures after response headers are sent are outside
this boundary. Retry performs a new GET, not an automatic business operation.
"""
from html import escape
from urllib.parse import quote

from fastapi import Request
from fastapi.responses import HTMLResponse
from app.web_language import web_language
from app.web_images import resilient_image

COPY = {
    "en": ("This page is temporarily unavailable", "We couldn’t load this page. Please try again.", "Try again", "Home"),
    "zh": ("页面暂时无法显示", "暂时无法加载此页面，请稍后重试。", "重试", "返回首页"),
    "ja": ("このページは一時的に表示できません", "ページを読み込めませんでした。もう一度お試しください。", "再試行", "ホーム"),
    "ko": ("일시적으로 페이지를 표시할 수 없습니다", "페이지를 불러오지 못했습니다. 다시 시도해 주세요.", "다시 시도", "홈으로"),
    "es": ("Esta página no está disponible temporalmente", "No pudimos cargar esta página. Inténtalo de nuevo.", "Reintentar", "Inicio"),
    "fr": ("Cette page est temporairement indisponible", "Impossible de charger cette page. Veuillez réessayer.", "Réessayer", "Accueil"),
    "de": ("Diese Seite ist vorübergehend nicht verfügbar", "Die Seite konnte nicht geladen werden. Bitte versuche es erneut.", "Erneut versuchen", "Startseite"),
}


def html_failure(request: Request) -> HTMLResponse:
    lang = web_language(request.query_params.get("lang"), request.headers.get("accept-language", ""), request.cookies.get("lang"))
    title, message, retry, home = COPY[lang]
    # Never use Host/Referer, a scheme-relative path, or arbitrary query values.
    # Quote decoded path metacharacters; retain only the negotiated language.
    path = "/" + request.url.path.lstrip("/")
    target = escape(quote(path, safe="/") + "?lang=" + lang, quote=True)
    html_lang = "zh-CN" if lang == "zh" else lang
    body = f'''<!doctype html><html lang="{html_lang}"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>{escape(title)} | Arcana Daily</title>
<style>*{{box-sizing:border-box}}body{{margin:0;background:#050817;color:#eee;font-family:system-ui,-apple-system,sans-serif;line-height:1.7}}main{{max-width:680px;margin:10vh auto;padding:24px;overflow-wrap:anywhere}}h1{{font-size:clamp(1.7rem,5vw,2.5rem);line-height:1.3;color:#f7e7b1}}img{{width:64px;height:96px;object-fit:cover;border-radius:8px}}nav{{display:flex;flex-wrap:wrap;gap:16px;margin-top:28px}}a{{display:inline-flex;align-items:center;justify-content:center;min-height:48px;min-width:48px;padding:10px 22px;border:1px solid #e6c36a;border-radius:8px;color:#e6c36a;text-decoration:none}}a:focus-visible{{outline:3px solid #fff;outline-offset:4px}}</style>
</head><body><main>{resilient_image('/assets/cards/card-back-small.webp', lang=lang, width=64, height=96)}<p>Arcana Daily</p>
<h1>{escape(title)}</h1><p>{escape(message)}</p><nav aria-label="{escape(retry)}"><a href="{target}">{escape(retry)}</a><a href="/?lang={lang}">{escape(home)}</a></nav>
</main></body></html>'''
    return HTMLResponse(body, status_code=500, headers={"Cache-Control": "private, no-cache", "Vary": "Accept-Language, Cookie"})
