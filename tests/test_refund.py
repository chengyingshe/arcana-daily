"""Compliance hotfix: public policies work without JavaScript or authentication."""
import asyncio
import json
import re
from pathlib import Path

import httpx
import pytest
from app.main import app
from app.web_seo import REFUND_LABELS


@pytest.mark.parametrize('lang', ['zh', 'en', 'ja', 'ko', 'es', 'fr', 'de'])
def test_refund_and_contact(lang):
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            response = await client.get('/refund?lang=' + lang)
            assert response.status_code == 200
            assert 'mailto:maximeshe@163.com' in response.text
            assert f'<h1>{__import__("html").escape(REFUND_LABELS[lang])}</h1>' in response.text
            assert 'hello@arcana-daily.com' not in response.text
            assert response.text.count('<section>') == 4
            assert ('3 个工作日' if lang == 'zh' else '3 business days') in response.text
            assert ('全额退款' if lang == 'zh' else 'full refund') in response.text
            assert '5–10' in response.text
            assert '<title>' + __import__("html").escape(REFUND_LABELS[lang]) in response.text
            for path in ['/privacy', '/terms']:
                text = (await client.get(path + '?lang=' + lang)).text
                assert 'mailto:maximeshe@163.com' in text
                assert '/refund?lang=' + lang in text
                assert 'hello@arcana-daily.com' not in text
            terms = (await client.get('/terms?lang=' + lang)).text
            assert terms.count('/refund?lang=' + lang) == 2
            assert 'US$9.99' in terms
    asyncio.run(check())


def test_price_and_refund_translations():
    source = (Path(__file__).parents[1] / 'frontend/src/main.jsx').read_text()
    # v2.11 extracts the same seven-language rows into a dedicated module.
    dictionaries = (Path(__file__).parents[1] / 'frontend/src/dictionaries.mjs').read_text()
    rows = json.loads(re.search(r'export const I18N_ROWS=(\[.*?\]);', dictionaries, re.S)[1])
    translations = {row[0]: row[1:] for row in rows}
    for key in ['proPrice', 'proSoon']:
        assert all('US$9.99' in text for text in translations[key])
    assert len([key for key in translations if key.startswith('refund')]) == 9
    assert all(translations['refundRequestBody'])
    assert 'hello@arcana-daily.com' not in source
