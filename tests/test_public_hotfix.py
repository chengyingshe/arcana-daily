import html
import pytest

from app.i18n import HTML_LANGS, SUPPORTED_LANGS
from app.main import _NOT_FOUND_COPY
from test_web_seo import frontend, get


@pytest.mark.parametrize('language', SUPPORTED_LANGS)
def test_unknown_path_returns_localized_404(language):
    response = get('/not-a-page-xyz', headers={'Accept-Language': language})
    assert response.status_code == 404
    assert f'<html lang="{HTML_LANGS[language]}">' in response.text
    i = SUPPORTED_LANGS.index(language)
    assert f'<h1>{html.escape(_NOT_FOUND_COPY["notFound"][i])}</h1>' in response.text
    assert f'href="/?lang={language}">{html.escape(_NOT_FOUND_COPY["backHome"][i])}</a>' in response.text
    assert '<meta name="robots" content="noindex, nofollow">' in response.text
    assert response.headers['cache-control'] == 'private, no-cache'
    assert response.headers['vary'] == 'Accept-Language, Cookie'


def test_collection_redirect_and_known_app_routes(frontend):
    response = get('/collection?lang=ko&utm_source=check')
    assert response.status_code == 301
    assert response.headers['location'] == '/mine?lang=ko&utm_source=check'
    for path in ['/mine', '/login', '/billing/return', '/admin/login', '/admin',
                 '/profile', '/verify/42', '/auth/github/callback', '/auth/google/callback']:
        assert get(path).status_code == 200, path
    for path in ['/verify/42/nope', '/auth/google/callback-nope', '/cards/no-such-card']:
        assert get(path).status_code == 404, path
    api = get('/api/no-such-endpoint')
    assert api.status_code == 404
    assert api.headers['content-type'].startswith('application/json')


@pytest.mark.parametrize('language', SUPPORTED_LANGS)
def test_pricing_and_odds_in_initial_html(frontend, language):
    pricing = get('/pricing?lang=' + language)
    assert pricing.status_code == 200
    for token in ('US$9.99', '20%', '12/40', '×2', 'mailto:maximeshe@163.com',
                  '/refund?lang=', '/terms?lang=', 'pricing-faq'):
        assert token in pricing.text.replace(" %", "%").replace("× ", "×")
    odds = get('/odds?lang=' + language)
    assert odds.status_code == 200
    for token in ('62%', '24%', '9%', '3.5%', '1%', '0.4%', 'SHA-256', '<table>', '>300<'):
        assert token in odds.text


def test_public_price_in_home_document(frontend):
    response = get('/?lang=en')
    assert response.status_code == 200
    for token in ('id="pricing"', 'US$9.99/month', '1/day', '3/day', '3 total uses', '12/40', '/pricing?lang=en'):
        assert token in response.text
