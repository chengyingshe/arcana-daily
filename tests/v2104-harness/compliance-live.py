import os
"""Check the isolated build's public compliance using raw HTTP, without JS."""
import json
from html.parser import HTMLParser
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener
from pathlib import Path

EVIDENCE = Path(os.environ.get('V2104_EVIDENCE', '/home/ubuntu/tarot-v2104-evidence'))
ORIGIN = 'http://127.0.0.1:4214'
LANGS = ('zh', 'en', 'ja', 'ko', 'es', 'fr', 'de')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.in_footer = False
        self.footer_links = []
        self.rows = 0
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        if tag == 'footer':
            self.in_footer = True
        if tag == 'a' and self.in_footer:
            self.footer_links.append(dict(attrs).get('href'))
        if tag == 'tr':
            self.rows += 1

    def handle_endtag(self, tag):
        if tag == 'footer':
            self.in_footer = False


opener = build_opener(ProxyHandler({}), NoRedirect())


def get(path):
    try:
        response = opener.open(ORIGIN + path, timeout=5)
    except HTTPError as exc:
        response = exc
    with response:
        return response.code, response.headers, response.read().decode('utf-8')


rows = []


def check(name, path, expected_status, content):
    row = dict(check=name, path=path, expectedStatus=expected_status, passed=False)
    try:
        status, headers, body = get(path)
        row.update(status=status, contentChecks=content(headers, body))
        row['passed'] = status == expected_status and all(row['contentChecks'].values())
    except Exception as exc:
        row['error'] = str(exc)
    rows.append(row)


for lang in LANGS:
    query = '?lang=' + lang
    check('pricing', '/pricing' + query, 200, lambda h, b: {
        key: key in b.replace(' %', '%').replace('× ', '×') for key in
        ('US$9.99', '20%', '12/40', '×2', 'pricing-faq', '/refund?lang=', '/terms?lang=', 'mailto:maximeshe@163.com')
    })
    check('odds_initial_html', '/odds' + query, 200, lambda h, b: {
        **{key: key in b for key in ('62%', '24%', '9%', '3.5%', '1%', '0.4%', 'SHA-256', '<table>', '>300<')},
        'all_six_rows': Page(b).rows == 6,
    })
    check('real_404', '/not-a-page' + query, 404, lambda h, b: {
        'not_indexable': '<meta name="robots" content="noindex">' in b,
        'visible_404': '<h1>404' in b,
    })
    check('collection_301', '/collection' + query, 301, lambda h, b: {
        'location_preserves_language': h.get('location') == '/mine' + query,
    })
    for path in ('/refund', '/privacy', '/terms', '/pricing', '/cards', '/cards/the-fool'):
        check('footer_contact', path + query, 200, lambda h, b: {
            'email_in_footer': 'mailto:maximeshe@163.com' in Page(b).footer_links,
            'no_old_contacts': not any(x in b for x in ('hello@arcana-daily.com', 'support@arcana-daily.example')),
        })
    check('refund_terms', '/refund' + query, 200, lambda h, b: {
        'four_policy_sections': b.count('<section>') == 4,
        'response_window': ('3 个工作日' if lang == 'zh' else '3 business days') in b,
        'full_refund': ('全额退款' if lang == 'zh' else 'full refund') in b,
        'refund_window': '5–10' in b,
    })
    check('terms_price', '/terms' + query, 200, lambda h, b: {'price': 'US$9.99' in b})

fingerprint = json.loads((EVIDENCE / 'candidate-build.json').read_text())['fingerprint']
passed = sum(row['passed'] for row in rows)
summary = dict(fingerprint=fingerprint, planned=len(rows), passed=passed, ok=passed == len(rows), rows=rows)
(EVIDENCE / 'compliance-summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
print(f'Compliance: {passed}/{len(rows)}')
raise SystemExit(not summary['ok'])
