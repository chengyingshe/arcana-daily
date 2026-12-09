"""Content contract for the shared full-length policies (no services required)."""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / 'data/legal_pages.json').read_text(encoding='utf-8'))
LANGS = {'zh', 'en', 'ja', 'ko', 'es', 'fr', 'de'}
IDS = {
    'privacy': ['scope', 'information', 'analytics', 'ai', 'storage', 'providers', 'retention', 'choices'],
    'terms': ['purpose', 'accounts', 'virtual-items', 'subscriptions', 'content', 'changes', 'liability'],
}


class LegalPagesDataTests(unittest.TestCase):
    def test_schema_and_full_language_coverage(self):
        self.assertEqual(DATA['schema_version'], 1)
        self.assertEqual(set(DATA['pages']), set(IDS))
        for kind, versions in DATA['pages'].items():
            self.assertEqual(set(versions), LANGS)
            for lang, page in versions.items():
                with self.subTest(kind=kind, lang=lang):
                    self.assertTrue(page['title'].strip())
                    self.assertIn('2026', page['updated'])
                    self.assertEqual([s['id'] for s in page['sections']], IDS[kind])
                    for section in page['sections']:
                        self.assertTrue(section['heading'].strip())
                        self.assertEqual(len(section['paragraphs']), 1)
                        self.assertGreater(len(section['paragraphs'][0]), 50)
                        self.assertNotRegex(section['paragraphs'][0], r'<[^>]+>')

    def test_no_english_fallback_or_repeated_sections(self):
        for kind, versions in DATA['pages'].items():
            en = versions['en']['sections']
            for lang, page in versions.items():
                with self.subTest(kind=kind, lang=lang):
                    texts = [s['paragraphs'][0] for s in page['sections']]
                    self.assertEqual(len(texts), len(set(texts)))
                    for i, text in enumerate(texts):
                        self.assertNotIn('Full policy text is currently available', text)
                        if lang != 'en':
                            self.assertNotEqual(text, en[i]['paragraphs'][0])
                            self.assertNotEqual(page['sections'][i]['heading'], en[i]['heading'])
                            # Catch accidentally pasted full English sentences, not product names.
                            for sentence in re.split(r'(?<=[.!?])\s+', en[i]['paragraphs'][0]):
                                if len(sentence) > 45:
                                    self.assertNotIn(sentence, text)

    def test_existing_facts_have_matching_anchors(self):
        for lang in LANGS:
            privacy = {s['id']: s['paragraphs'][0] for s in DATA['pages']['privacy'][lang]['sections']}
            terms = {s['id']: s['paragraphs'][0] for s in DATA['pages']['terms'][lang]['sections']}
            with self.subTest(lang=lang):
                self.assertIn('18', privacy['scope'])
                self.assertIn('18', terms['purpose'])
                for anchor in ['Dodo Payments', 'SMTP', 'GitHub', 'Google', 'OAuth']:
                    self.assertIn(anchor, privacy['providers'])
                self.assertIn('Redis', privacy['analytics'])
                self.assertIn('MCP', privacy['ai'])
                self.assertIn('Dodo Payments', terms['subscriptions'])
                self.assertRegex(terms['subscriptions'], r'9[.,]99')
                # The contact is supplied from existing runtime configuration, not hardcoded here.
                self.assertNotIn('@', json.dumps([privacy, terms], ensure_ascii=False))


if __name__ == '__main__':
    unittest.main()
