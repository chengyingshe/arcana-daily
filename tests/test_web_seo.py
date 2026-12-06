import asyncio
import json
import re
import xml.etree.ElementTree as ET

import httpx
import pytest
from PIL import Image

from app import main
from app.i18n import SUPPORTED_LANGS, HTML_LANGS
from app.web_seo import LABELS, SITE_URL


def get(path, **kwargs):
    async def request():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test') as client:
            return await client.get(path, **kwargs)
    return asyncio.run(request())


@pytest.fixture
def frontend(tmp_path, monkeypatch):
    (tmp_path/'index.html').write_text('<!doctype html><html lang="zh"><head><title>Old</title><meta name="description" content="old"></head><body><div id="root"></div><script src="/assets/test.js"></script></body></html>')
    monkeypatch.setattr(main, 'DIST', tmp_path)


@pytest.mark.parametrize('path', ['/', '/cards', '/cards/the-fool', '/odds', '/leaderboard', '/connect', '/privacy', '/terms', '/pricing'])
@pytest.mark.parametrize('lang', SUPPORTED_LANGS)
def test_public_metadata(frontend, path, lang):
    response = get(path+'?lang='+lang, headers={'Accept-Language':'zh-TW'})
    assert response.status_code == 200
    assert response.headers['vary'] == 'Accept-Language'
    text = response.text
    assert f'<html lang="{HTML_LANGS[lang]}"' in text
    assert text.count('<title>') == 1
    assert text.count('name="description"') == 1
    assert f'rel="canonical" href="{SITE_URL}{path}?lang={lang}"' in text
    assert 'property="og:title"' in text and 'property="og:description"' in text
    assert 'property="og:image"' in text and 'property="og:type"' in text
    assert 'name="twitter:card" content="summary_large_image"' in text
    assert text.count('rel="alternate"') == 8
    assert f'hreflang="x-default" href="{SITE_URL}{path}?lang=en"' in text
    assert 'noindex' not in text


@pytest.mark.parametrize('header,lang', [('en-US','en'), ('ja','ja'), ('pt','en'), ('zh-TW','zh')])
def test_header_language(frontend, header, lang):
    for path in ['/', '/cards/the-fool', '/privacy']:
        assert f'<html lang="{HTML_LANGS[lang]}"' in get(path, headers={'Accept-Language':header}).text


def test_structured_data_and_chrome(frontend):
    home = get('/?lang=en').text
    data = json.loads(re.search(r'application/ld\+json">(.*?)</script>', home).group(1))
    assert [v['@type'] for v in data['@graph']] == ['WebSite', 'WebApplication']
    detail = get('/cards/the-fool?lang=zh').text
    data = json.loads(re.search(r'application/ld\+json">(.*?)</script>', detail).group(1))
    assert data['@type'] == 'CreativeWork' and data['name'] == '愚者'
    assert data['inLanguage'] == 'zh'
    assert '<header>' in detail and '<footer>' in detail and '<select name="lang"' in detail
    assert '传说' in detail and '去抽牌' in detail and '登录查看拥有状态' in detail
    assert 'fetchpriority="high"' in detail
    assert 'width="720" height="1080"' in detail
    assert '/api/me/collection/cards' in detail
    cards = get('/cards?lang=en').text
    assert cards.count('loading="lazy"') == 75
    assert cards.count('loading="eager"') == 3
    assert cards.count('width="720" height="1080"') == 78


def test_sitemap_and_robots():
    root = ET.fromstring(get('/sitemap.xml').text)
    assert len(root) == (78+8)*7 == 602
    ns = {'s':'http://www.sitemaps.org/schemas/sitemap/0.9', 'x':'http://www.w3.org/1999/xhtml'}
    for url in root:
        assert len(url.findall('x:link',ns)) == 8
        assert url.find('s:lastmod',ns).text
        assert url.findall('x:link',ns)[-1].attrib['href'].endswith('?lang=en')
    robots = get('/robots.txt').text
    for value in ['Disallow: /admin','Disallow: /api','Content-Signal:', f'Sitemap: {SITE_URL}/sitemap.xml']:
        assert value in robots


@pytest.mark.parametrize('lang', SUPPORTED_LANGS)
def test_legal_readable_without_javascript(lang):
    for path, index in [('/privacy',5),('/terms',6)]:
        text = get(path+'?lang='+lang).text
        assert f'<h1>{LABELS[lang][index]}</h1>' in text
        assert text.count('<section>') >= 7
        assert 'mailto:' in text
        assert f'<div lang="{"zh" if lang == "zh" else "en"}">' in text
    privacy = get('/privacy?lang='+lang).text
    assert 'Dodo Payments' in privacy and 'GitHub' in privacy and 'Google' in privacy
    assert 'IP' in privacy and 'Redis' in privacy


def test_skill_is_markdown_with_safety_rules(frontend):
    response = get('/skill/tarot-day-card/SKILL.md')
    assert response.status_code == 200
    assert response.headers['content-type'].startswith('text/markdown')
    assert response.text == (main.ROOT/'skill/tarot-day-card/SKILL.md').read_text()
    assert '<div id="root">' not in response.text
    for required in ['脱敏', '不抽牌、不配图', '不以改写问题绕过危机保护', 'findahelpline.org', 'tarot_card_meaning']:
        assert required in response.text


def test_brand_image_and_private_noindex(frontend):
    response = get('/assets/brand/og.png')
    assert response.status_code == 200 and response.headers['content-type'] == 'image/png'
    with Image.open(main.ROOT/'assets/brand/og.png') as image:
        assert image.size == (1200,630)
    assert 'noindex, nofollow' in get('/admin').text
    assert get('/cards/does-not-exist').status_code == 404
    assert main.app.version == '2.10.1'


@pytest.mark.parametrize('path', ['/', '/profile', '/billing/return', '/cards', '/cards/the-fool', '/privacy', '/terms', '/odds'])
def test_language_html_never_shared_cached(frontend, path):
    for lang in ['ja', 'zh', 'ko', 'en', 'pt-BR']:
        for _ in range(2):
            response = get(path, headers={'Accept-Language': lang})
            assert response.headers['cache-control'] == 'private, no-cache'
            assert 'Accept-Language' in response.headers['vary']
            expected = HTML_LANGS.get(lang, 'en')
            assert f'<html lang="{expected}"' in response.text


def test_assets_openapi_and_draw_anchor(frontend):
    assert get('/assets/brand/og.png').headers['cache-control'] == 'public, max-age=31536000, immutable'
    schema = get('/openapi.json')
    assert schema.headers['cache-control'] == 'no-cache'
    assert schema.json()['info']['version'] == '2.10.1'
    assert '/?lang=en#daily-entry' in get('/cards/the-fool?lang=en').text
    assert 'id="daily-entry"' in (main.ROOT/'frontend/src/main.jsx').read_text()
