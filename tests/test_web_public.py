"""Public routes are ASGI tested without lifespan, database, or external calls."""
import asyncio
from datetime import date
import html
import json
import re
import httpx
import pytest
from app import main, web_public
from app.i18n import SUPPORTED_LANGS
from app.web_seo import SITE_URL


def get(path, **kwargs):
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
            return await client.get(path,**kwargs)
    return asyncio.run(run())


@pytest.mark.parametrize('lang', SUPPORTED_LANGS)
@pytest.mark.parametrize('path', [*web_public.PUBLIC_PATHS,'/today/2026-12-02','/odds'])
def test_public_routes_and_reusable_body(lang,path,monkeypatch):
    monkeypatch.setattr(web_public,'today',lambda:date(2026,12,3))
    response=get(path+'?lang='+lang)
    assert response.status_code==200
    assert response.headers['cache-control']=='private, no-cache'
    assert response.headers['vary']=='Accept-Language, Cookie'
    api=get('/api/public-page',params={'path':path,'lang':lang}).json()
    assert api['html'] in response.text
    assert api['title']==html.unescape(re.search('<title>(.*?)</title>',response.text).group(1))
    assert 'id="seo-content"' in response.text
    assert f'{SITE_URL}{path}?lang={lang}' in response.text
    schemas=[json.loads(x) for x in re.findall(r'application/ld\+json">(.*?)</script>',response.text)]
    assert {'Organization','BreadcrumbList'} <= {x['@type'] for x in schemas}
    assert all('sameAs' not in x for x in schemas)
    if api['faq']:
        faq=next(x for x in schemas if x['@type']=='FAQPage')
        for item,pair in zip(faq['mainEntity'],api['faq']):
            assert item['name']==pair['question']
            assert item['acceptedAnswer']['text']==pair['answer']
            assert html.escape(pair['question']) in api['html']
            assert html.escape(pair['answer']) in api['html']


@pytest.mark.parametrize('path',['/today/2026-02-30','/today/2026-01-01','/today/2099-01-01','/today/2026-12-2','/today/private'])
def test_archive_rejects_invalid_future_and_prelaunch(path):
    response=get(path)
    assert response.status_code==404
    assert 'noindex' in response.text


def test_language_preference_and_no_private_access(monkeypatch):
    monkeypatch.setattr(web_public,'today',lambda:date(2026,12,3))
    a=get('/today/2026-12-02?lang=en').text
    b=get('/today/2026-12-02?lang=en',headers={'Authorization':'Bearer private-user-placeholder'}).text
    assert a==b
    assert get('/about',headers={'Cookie':'lang=ko','Accept-Language':'ja'}).text.find('소개')>=0
    assert 'について' in get('/about?lang=ja',headers={'Cookie':'lang=ko'}).text
    assert '개인' in get('/about',headers={'Cookie':'lang=ko'}).text
    assert get('/api/public-page?path=/mine').status_code==404


def test_odds_matches_engine():
    from app.services.draw_engine import RARITY_PROBABILITIES,genesis_probability
    body=get('/odds?lang=en').text
    for value in RARITY_PROBABILITIES.values():
        assert f'{value/sum(RARITY_PROBABILITIES.values())*100:.6f}%' in body
    assert f'{genesis_probability(20,is_pro=True)*100:.4f}%' in body
    assert '<td>20</td><td>12</td>' in body
    assert '<td>60</td><td>40</td>' in body
    assert '10.00%' in body and '20.00%' in body


def test_reference_table_and_llms():
    body=get('/tarot-meanings?lang=en').text
    assert body.count('<tbody>')==5
    assert body.count('<td><a href="/cards/')==78
    for path in ('/llms.txt','/llms-full.txt'):
        response=get(path)
        assert response.status_code==200
        assert response.headers['content-type'].startswith('text/plain')
        assert '/cards/the-fool?lang=en' in response.text
        assert '/today?lang=en' in response.text
    assert len(get('/llms-full.txt').text)>len(get('/llms.txt').text)


def test_indexnow_hosting_only(monkeypatch):
    # Fixed, public dummy fixture: no production secret generated or printed.
    monkeypatch.setenv('INDEXNOW_KEY','public-test-fixture')
    assert get('/public-test-fixture.txt').status_code==200
    assert get('/wrong-fixture.txt').status_code==404
    monkeypatch.delenv('INDEXNOW_KEY')
    assert get('/public-test-fixture.txt').status_code==404


def test_card_article_api_and_ssr_share_source(monkeypatch,tmp_path):
    folder=tmp_path/'data/card_articles';folder.mkdir(parents=True)
    (folder/'the-fool.json').write_text(json.dumps({'languages':{'en':{'title':'Fixture article','sections':{'overview':{'heading':'Editorial overview','body':'One paragraph.\n\nSecond paragraph with <safe> text.'}}}}}))
    monkeypatch.setattr(web_public,'ROOT',tmp_path)
    api=get('/api/public-page?path=/cards/the-fool&lang=en')
    assert api.status_code==200
    assert api.json()['html'] in get('/cards/the-fool?lang=en').text
    assert '&lt;safe&gt;' in api.json()['html']
    assert get('/api/public-page?path=/cards/the-fool&lang=ja').status_code==404
    assert web_public.card_article('../private','en') is None


@pytest.mark.parametrize('path',['/privacy','/terms'])
@pytest.mark.parametrize('lang',SUPPORTED_LANGS)
def test_legal_article_survives_react_root_replacement(path,lang):
    text=get(path+'?lang='+lang).text
    # React captures this server-rendered main at module evaluation, before it
    # replaces the root. Rendering it here keeps the article above the footer.
    opening = '<main class="page public-article" data-ssr-layout id="seo-content">'
    assert opening in text
    retained = text.split(opening, 1)[1].split('</main>', 1)[0]
    assert text.index(opening) < text.index('<footer>')
    assert f'<article class="legal" lang="{lang}">' in retained
    assert retained.count('<section>')>=7
    assert text.count('id="seo-content"')==1
    assert text.count('<article class="legal"')==1


def test_calendar_lastmod_advances_at_real_utc_boundary(tmp_path,monkeypatch):
    from app.web_seo import content_lastmod,content_fingerprint
    folder=tmp_path/'data/public_pages';folder.mkdir(parents=True)
    pages={path:{'sha256':content_fingerprint(tmp_path,path),'updated_at':'2026-12-02T19:00:00+00:00'} for path in ('/today','/today/archive')}
    (folder/'manifest.json').write_text(json.dumps({'pages':pages}))
    monkeypatch.setattr(web_public,'today',lambda:date(2026,12,2))
    assert content_lastmod(tmp_path,'/today')=='2026-12-02T19:00:00+00:00'
    monkeypatch.setattr(web_public,'today',lambda:date(2026,12,3))
    assert content_lastmod(tmp_path,'/today')=='2026-12-03T00:00:00+00:00'
    assert content_lastmod(tmp_path,'/today/archive')=='2026-12-03T00:00:00+00:00'
    # New dates require no filesystem write; historical dates remain stable.
    assert content_lastmod(tmp_path,'/today/2026-12-03')=='2026-12-03T00:00:00+00:00'
    assert content_lastmod(tmp_path,'/today/2026-12-02')=='2026-12-02T19:00:00+00:00'
    assert content_lastmod(tmp_path,'/today/2026-12-04') is None
    # An unrecorded editorial change still invalidates calendar lastmod.
    (folder/'en.json').write_text('{}')
    assert content_lastmod(tmp_path,'/today') is None
    assert content_lastmod(tmp_path,'/today/2026-12-03') is None
