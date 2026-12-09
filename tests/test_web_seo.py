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


@pytest.mark.parametrize('path', ['/', '/cards', '/cards/the-fool', '/odds', '/leaderboard', '/connect', '/privacy', '/terms'])
@pytest.mark.parametrize('lang', SUPPORTED_LANGS)
def test_public_metadata(frontend, path, lang):
    response = get(path+'?lang='+lang, headers={'Accept-Language':'zh-TW'})
    assert response.status_code == 200
    assert response.headers['vary'] == 'Accept-Language, Cookie'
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
    assert data['@graph'][0]['@type'] == 'DefinedTerm' and data['@graph'][0]['name'] == '愚者'
    assert data['@graph'][0]['inLanguage'] == 'zh'
    assert len(data['@graph']) == 1
    assert '<header>' in detail and '<footer>' in detail and '<details class="site-language"' in detail
    assert '传说' in detail and '去抽牌' in detail and '登录查看拥有状态' in detail
    assert '<object class="resilient-image" type="image/webp"' in detail
    assert 'width="720" height="1080"' in detail
    assert '/api/me/collection/cards' in detail
    cards = get('/cards?lang=en').text
    # Native object fallback also works with scripting disabled; picture/onerror
    # cannot provide a decoding-error fallback in that environment.
    assert cards.count('<object class="resilient-image"') == 78
    assert cards.count('data:image/svg+xml;charset=utf-8,') == 78
    assert cards.count('width="720" height="1080"') == 156


@pytest.mark.parametrize('lang', SUPPORTED_LANGS)
def test_native_image_fallback_localized_and_escaped(lang):
    from app.web_images import IMAGE_UNAVAILABLE, resilient_image
    from urllib.parse import unquote
    markup = resilient_image('/assets/test.webp', '<unsafe>"', lang=lang)
    assert '<unsafe>' not in markup
    assert '&lt;unsafe&gt;&quot;' in markup
    assert IMAGE_UNAVAILABLE[lang] in unquote(markup)
    assert 'onerror=' not in markup
    assert '</object>' in markup and 'data:image/svg+xml' in markup


def test_sitemap_and_robots():
    root = ET.fromstring(get('/sitemap.xml').text)
    from app.web_public import PUBLIC_PATHS, archive_dates
    assert len(root) == (78+8+len(PUBLIC_PATHS)+len(archive_dates()))*7
    ns = {'s':'http://www.sitemaps.org/schemas/sitemap/0.9', 'x':'http://www.w3.org/1999/xhtml'}
    for url in root:
        assert len(url.findall('x:link',ns)) == 8
        lastmod = url.find('s:lastmod',ns)
        if lastmod is not None:
            from datetime import datetime
            datetime.fromisoformat(lastmod.text)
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
        assert f'<article class="legal" lang="{lang}">' in text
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
    assert main.app.version == '2.11.0'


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
    assert schema.json()['info']['version'] == '2.11.0'
    assert '/?lang=en#daily-entry' in get('/cards/the-fool?lang=en').text
    assert 'id="daily-entry"' in (main.ROOT/'frontend/src/main.jsx').read_text()


@pytest.mark.parametrize('lang', SUPPORTED_LANGS)
@pytest.mark.parametrize('path', ['/mine','/profile','/login','/verify/42','/billing/return','/admin','/admin/login','/spread','/day','/day-card','/cards','/cards/the-fool','/privacy','/terms','/missing-page'])
def test_shared_metadata_contract(frontend, path, lang):
    import html
    page = get(path+'?lang='+lang)
    copy = get('/api/site-metadata', params={'path':path,'lang':lang}).json()
    assert f'<title>{html.escape(copy["title"])}</title>' in page.text
    assert f'name="description" content="{html.escape(copy["description"], quote=True)}"' in page.text
    assert f'property="og:title" content="{html.escape(copy["title"], quote=True)}"' in page.text
    assert page.status_code == (404 if path == '/missing-page' else 200)


@pytest.mark.parametrize('path', ['/cards','/cards/the-fool','/privacy','/terms','/profile'])
def test_cookie_language_and_explicit_override(frontend, path):
    headers={'Cookie':'lang=ko','Accept-Language':'zh'}
    assert '<html lang="ko"' in get(path,headers=headers).text
    assert '<html lang="ja"' in get(path+'?lang=ja',headers=headers).text
    assert '<html lang="zh-CN"' in get(path,headers={'Cookie':'lang=invalid','Accept-Language':'zh'}).text


@pytest.mark.parametrize('path', ['/cards','/cards/the-fool','/privacy','/terms'])
def test_prerendered_body_has_spa_takeover_assets(frontend, path):
    text=get(path+'?lang=en').text
    assert '<div id="root"><header>' in text
    assert '<h1>' in text
    assert 'src="/assets/test.js"' in text
    assert 'id="ssr-fallback-style"' in text


@pytest.mark.parametrize('path', ['/missing-page','/cards/missing-card'])
def test_real_localized_html_not_found(frontend, path):
    response=get(path+'?lang=ko')
    assert response.status_code == 404
    assert response.headers['content-type'].startswith('text/html')
    assert '페이지를 찾을 수 없습니다' in response.text
    assert 'noindex, nofollow' in response.text
    assert '<div id="root">' in response.text


def test_unknown_api_is_not_spa(frontend):
    response=get('/api/missing')
    assert response.status_code == 404
    assert response.json()['code'] == 'not_found'


def test_legacy_error_compatibility():
    from app.web_errors import error_payload, ERROR_CODES
    for text, code in ERROR_CODES.items():
        assert error_payload(text,400) == {'error':text,'code':code}
    assert error_payload({'error':'daily_limit','remaining':0},429) == {'error':'daily_limit','remaining':0,'code':'daily_limit'}
    assert error_payload({'code':'provider_unavailable','retry':True},503) == {'code':'provider_unavailable','retry':True}


def test_historical_reading_language_is_nullable():
    from app.models.tarot import Reading
    assert Reading.__table__.c.lang.nullable
    assert Reading.__table__.c.lang.default is None


def test_login_validation_returns_code_without_echoing_secrets():
    async def request():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test') as client:
            return await client.post('/api/v1/auth/send-code',json={'email':'secret-not-an-email'})
    response=asyncio.run(request())
    assert response.status_code == 422
    assert response.json() == {'error':'validation_error','code':'validation_error'}
    assert 'secret-not-an-email' not in response.text


def test_unknown_path_metadata_escapes_attributes(frontend):
    response=get('/missing%22%3E%3Cscript%3Ealert(1)%3C/script%3E')
    assert response.status_code == 404
    assert '<script>alert(1)</script>' not in response.text


@pytest.mark.parametrize('path', ['/','/cards','/cards/the-fool','/privacy','/terms'])
def test_same_url_zh_ko_zh_cookie_sequence_never_shared_cached(frontend, path):
    for lang in ['zh','ko','zh']:
        response=get(path,headers={'Cookie':'lang='+lang,'Accept-Language':'en'})
        assert f'<html lang="{HTML_LANGS[lang]}"' in response.text
        assert response.headers['cache-control'] == 'private, no-cache'
        assert 'Cookie' in response.headers['vary']


def test_card_detail_contains_all_localized_meanings():
    from app.tarot_api import card, pub, BY_SLUG
    # Base-card lookup performs no database query; lists intentionally stay lean.
    detail=asyncio.run(card('the-fool',None))
    listing=pub(BY_SLUG['the-fool'],False)
    for lang in SUPPORTED_LANGS:
        for field in ['upright','reversed','reflection']:
            assert detail[field+'_'+lang] or detail[field+'_en']
            assert field+'_'+lang not in listing


@pytest.mark.parametrize('lang', SUPPORTED_LANGS)
def test_home_answer_and_card_schema_with_visible_faq(frontend, lang):
    import html
    from app.web_seo import DESCRIPTIONS, _HOME_HERO
    home=get('/?lang='+lang).text
    assert f'<h1>{html.escape(_HOME_HERO[lang][1])}</h1>' in home
    assert html.escape(DESCRIPTIONS[lang]) in home.split('</head>')[1]
    for card in main.CARDS:
        text=get('/cards/'+card['slug']+'?lang='+lang).text
        graph=json.loads(re.search(r'application/ld\+json">(.*?)</script>',text).group(1))['@graph']
        assert graph[0]['@type']=='DefinedTerm'
        assert len(graph)==1
        schemas=[json.loads(value) for value in re.findall(r'application/ld\+json">(.*?)</script>',text)]
        faq=next(value for value in schemas if value.get('@type')=='FAQPage')
        visible=text.split('</head>',1)[1]
        assert 3 <= len(faq['mainEntity']) <= 5
        for item in faq['mainEntity']:
            assert '<h3>'+html.escape(item['name'])+'</h3>' in visible
            assert '<p>'+html.escape(item['acceptedAnswer']['text'])+'</p>' in visible
        assert 'aggregateRating' not in text


def test_training_allowed_and_private_paths_disallowed():
    text=get('/robots.txt').text
    assert 'ai-train=yes' in text and 'ai-train=no' not in text
    for path in ['/admin','/api','/mine','/profile','/billing','/login','/auth','/verify']:
        assert 'Disallow: '+path+'\n' in text


def test_indexnow_key_requires_valid_configuration(frontend, monkeypatch):
    monkeypatch.setenv('INDEXNOW_KEY','test-indexnow-key-12345')
    response=get('/test-indexnow-key-12345.txt')
    assert response.status_code==200 and response.text=='test-indexnow-key-12345'
    assert response.headers['content-type'].startswith('text/plain')
    monkeypatch.setenv('INDEXNOW_KEY','bad')
    assert get('/bad.txt').status_code==404


def test_lastmod_uses_content_history_not_checkout_mtime(tmp_path):
    import subprocess
    from app.web_seo import content_lastmod
    def git(*args):
        return subprocess.run(['git','-C',str(tmp_path),*args],check=True,capture_output=True,text=True)
    git('init')
    (tmp_path/'app').mkdir()
    (tmp_path/'app/main.py').write_text('# source')
    git('add','.')
    git('-c','user.name=Test','-c','user.email=test@example.invalid','commit','-m','fixture')
    expected=git('log','-1','--format=%cI').stdout.strip()
    assert content_lastmod(tmp_path,'/') is None
    from app.web_seo import content_fingerprint
    (tmp_path/'data/public_pages').mkdir(parents=True)
    (tmp_path/'data/public_pages/manifest.json').write_text(json.dumps({'pages':{'/':{'sha256':content_fingerprint(tmp_path,'/'),'updated_at':expected}}}))
    assert content_lastmod(tmp_path,'/')==expected
    import os
    os.utime(tmp_path/'app/main.py',(1,1))
    assert content_lastmod(tmp_path,'/')==expected
    (tmp_path/'app/main.py').write_text('# changed')
    assert content_lastmod(tmp_path,'/') is None
    assert content_lastmod(tmp_path/'missing','/') is None


@pytest.mark.parametrize("path, active", [("/", "/"), ("/today", "/"), ("/cards", "/cards"), ("/pricing", None), ("/cards/the-fool", "/cards"), ("/odds", "/odds"), ("/refund", None), ("/not-a-page", None)])
@pytest.mark.parametrize("lang", SUPPORTED_LANGS)
def test_shared_ssr_navigation(frontend, path, active, lang):
    response = get(path + "?lang=" + lang)
    assert response.status_code == (404 if path == "/not-a-page" else 200)
    header = re.search(r"<header>(.*?)</header>", response.text, re.S).group(1)
    entries = re.findall(r'<a class="site-nav-link" href="([^"?]+)\?lang=([^"]+)"([^>]*)>([^<]+)</a>', header)
    assert [url for url, _, _, _ in entries] == ["/", "/cards", "/odds", "/connect", "/leaderboard", "/mine"]
    assert all(code == lang and name.strip() for _, code, _, name in entries)
    assert [url for url, _, attrs, _ in entries if 'aria-current="page"' in attrs] == ([active] if active else [])
    assert 'class="site-language"' in header and 'class="billing-nav-slot"' in header
