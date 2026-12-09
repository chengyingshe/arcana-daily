"""Request-only ASGI tests: no lifespan, database, Redis or production service."""
import asyncio
from html.parser import HTMLParser
from unittest.mock import Mock

import httpx
import pytest
from fastapi import HTTPException, Request

from app import main
from app.i18n import HTML_LANGS, SUPPORTED_LANGS
from app.web_fallback import COPY, html_failure


def get(path, **kwargs):
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app, raise_app_exceptions=False), base_url="http://test") as client:
            return await client.get(path, **kwargs)
    return asyncio.run(run())


@pytest.mark.parametrize("lang", SUPPORTED_LANGS)
@pytest.mark.parametrize("path,renderer", [
    ("/privacy", "legal_body"), ("/terms", "legal_body"),
    ("/odds", "public_page"), ("/about", "public_page"),
    ("/cards", "_page"), ("/cards/the-fool", "_page"),
    ("/", "page_metadata"), ("/profile", "page_metadata"),
    ("/missing", "_page"),
])
def test_render_failure(monkeypatch, tmp_path, lang, path, renderer):
    (tmp_path / "index.html").write_text('<html><head></head><body><div id="root"></div></body></html>')
    monkeypatch.setattr(main, "DIST", tmp_path)
    render = Mock(side_effect=RuntimeError("PRIVATE_EXCEPTION_SENTINEL"))
    monkeypatch.setattr(main, renderer, render)
    response = get(path + "?lang=" + lang)
    assert render.called
    assert response.status_code == 500
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "private, no-cache"
    assert response.headers["vary"] == "Accept-Language, Cookie"
    assert f'<html lang="{HTML_LANGS[lang]}">' in response.text
    assert all(text in response.text for text in COPY[lang])
    assert f'href="{path}?lang={lang}"' in response.text
    assert "PRIVATE_EXCEPTION_SENTINEL" not in response.text
    assert "Internal Server Error" not in response.text
    assert "<script" not in response.text


def test_missing_build_and_language_precedence(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "DIST", tmp_path)
    for path, headers, lang in [
        ("/profile", {"Accept-Language": "ja"}, "ja"),
        ("/profile", {"Accept-Language": "ja", "Cookie": "lang=ko"}, "ko"),
        ("/profile?lang=fr", {"Cookie": "lang=ko"}, "fr"),
        ("/profile?lang=unsupported", {"Accept-Language": "ja"}, "en"),
    ]:
        response = get(path, headers=headers)
        assert response.status_code == 500
        assert COPY[lang][0] in response.text


def test_http_error_and_api_contract(monkeypatch):
    for detail in ("not_found", {"error": "custom"}):
        monkeypatch.setattr(main, "public_page", Mock(side_effect=HTTPException(503, detail)))
        assert get("/odds?lang=ko").status_code == 500
        response = get("/api/public-page?path=/odds", headers={"Accept": "text/html"})
        assert response.status_code == 503
        assert response.json() == main.error_payload(detail, 503)
    monkeypatch.setattr(main, "public_page", Mock(side_effect=RuntimeError("private")))
    response = get("/api/public-page?path=/odds", headers={"Accept": "text/html"})
    assert response.status_code == 500
    assert not response.headers["content-type"].startswith("text/html")
    assert get("/api/unknown").json() == main.error_payload("not_found", 404)
    assert get("/health").json() == {"status": "ok"}


def test_billing_contract_unchanged():
    req = Request({"type": "http", "path": "/api/v1/billing/test", "headers": []})
    for detail in ("payment_required", {"error": "payment_required", "remaining": 0}):
        response = asyncio.run(main.http_error(req, HTTPException(402, detail)))
        import json
        assert response.status_code == 402
        assert json.loads(response.body) == (detail if isinstance(detail, dict) else {"error": detail})


@pytest.mark.parametrize("path", ['//evil.example/<x>"', '/\\evil.example/\n', '/privacy/<script>alert(1)</script>'])
def test_retry_is_local_and_escaped(path):
    request = Request({"type": "http", "method": "GET", "scheme": "http", "server": ("untrusted.invalid", 80), "path": path, "query_string": b'lang=en&token=PRIVATE_QUERY', "headers": []})
    text = html_failure(request).body.decode()
    class Links(HTMLParser):
        targets = []
        def handle_starttag(self, tag, attrs):
            if tag == "a": self.targets.append(dict(attrs)["href"])
    parser = Links()
    parser.feed(text)
    assert all(x.startswith("/") and not x.startswith("//") and "\\" not in x for x in parser.targets)
    assert "PRIVATE_QUERY" not in text and "untrusted.invalid" not in text
    assert "<script>" not in text


def test_retry_can_recover(monkeypatch):
    original = main.legal_body
    monkeypatch.setattr(main, "legal_body", Mock(side_effect=RuntimeError("injected")))
    assert get("/privacy?lang=de").status_code == 500
    monkeypatch.setattr(main, "legal_body", original)
    assert get("/privacy?lang=de").status_code == 200
