#!/usr/bin/env python3
"""Offline regression tests for article gates; no API or credentials required."""
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import gen_card_articles as gen


class ArticleTests(unittest.TestCase):
    def article(self):
        return {'title': 'The Fool', 'sections': {
            key: {'heading': key, 'body': (key + ' ') * 95}
            for key in gen.SECTIONS}}

    def test_english_lengths_and_sections(self):
        article = self.article()
        self.assertEqual(gen.validate(article, 'en'), [])
        article['sections'].pop('love')
        self.assertIn('exactly eight named sections required', gen.validate(article, 'en'))

    def test_duplicate_and_placeholder(self):
        article = self.article()
        article['sections']['career']['body'] = article['sections']['love']['body']
        self.assertIn('duplicate section body', gen.validate(article, 'en'))
        article['sections']['money']['body'] += ' TODO'
        self.assertTrue(any('placeholder' in e for e in gen.validate(article, 'en')))

    def test_spanish_todo_is_not_placeholder(self):
        article = self.article()
        article['sections']['upright']['body'] += ' No necesitas saberlo todo antes de empezar.'
        self.assertEqual(gen.validate(article, 'es'), [])

    def test_heading_does_not_count(self):
        article = self.article()
        before = gen.metrics(article, 'en')
        article['title'] = 'title ' * 1000
        article['sections']['love']['heading'] = 'heading ' * 1000
        self.assertEqual(before, gen.metrics(article, 'en'))

    def test_cjk_is_not_whitespace_word_count(self):
        article = self.article()
        for i, value in enumerate(article['sections'].values()):
            value['body'] = chr(0x4e00 + i) * 150
        self.assertEqual(gen.metrics(article, 'zh')['cjk_characters'], 1200)
        self.assertEqual(gen.validate(article, 'zh'), [])
        self.assertTrue(gen.validate(article, 'ja'))
        self.assertTrue(gen.validate(article, 'ko'))

    def test_detects_unlocalized_words_but_allows_deck_name(self):
        article = self.article()
        for i, value in enumerate(article['sections'].values()):
            value['body'] = chr(0x4e00 + i) * 150
        article['sections']['symbolism']['body'] += ' Rider–Waite–Smith TORA'
        self.assertEqual(gen.validate(article, 'zh'), [])
        article['sections']['symbolism']['body'] += ' visibly'
        self.assertTrue(any('Latin words' in e for e in gen.validate(article, 'zh')))

    def test_public_source_allowlist(self):
        card = json.loads((gen.ROOT / 'data/cards.json').read_text())[0]
        card['private_user'] = 'NEVER_SEND'
        card['internal_project'] = 'NEVER_SEND'
        payload = json.dumps(gen.messages(card, 'en'))
        self.assertNotIn('NEVER_SEND', payload)
        self.assertNotIn('image_prompt_subject', payload)
        self.assertNotIn('slug', payload)

    def test_checkpoint_resume_no_requests(self):
        card = json.loads((gen.ROOT / 'data/cards.json').read_text())[0]
        with tempfile.TemporaryDirectory() as directory:
            config = SimpleNamespace(output=Path(directory), evidence=Path(directory))
            doc = {'schema_version': 1, 'slug': card['slug'],
                   'source_sha256': gen.digest(gen.public_source(card)),
                   'languages': {lang: self.article() for lang in gen.LANGUAGES}}
            gen.atomic_save(config.output / (card['slug'] + '.json'), doc)
            with patch.object(gen, 'validate', return_value=[]), patch.object(gen, 'request_article') as request:
                self.assertTrue(gen.generate_card(card, config))
                request.assert_not_called()

    def test_malformed_article_is_rejected(self):
        for value in (None, [], 'text', {'title': 'x', 'sections': []}):
            self.assertTrue(gen.validate(value, 'en'))
            self.assertIsInstance(gen.metrics(value, 'en'), dict)

    def test_invalid_english_invalidates_translations(self):
        card = json.loads((gen.ROOT / 'data/cards.json').read_text())[0]
        with tempfile.TemporaryDirectory() as directory:
            config = SimpleNamespace(output=Path(directory), evidence=Path(directory))
            path = config.output / (card['slug'] + '.json')
            gen.atomic_save(path, {'schema_version': 1, 'slug': card['slug'],
                'source_sha256': gen.digest(gen.public_source(card)),
                'languages': {'en': {}, 'zh': self.article()}})
            with patch.object(gen, 'request_article', side_effect=RuntimeError('failed')):
                self.assertFalse(gen.generate_card(card, config))
            self.assertEqual(json.loads(path.read_text())['languages'], {})

    def test_http_error_is_logged_safely(self):
        card = json.loads((gen.ROOT / 'data/cards.json').read_text())[0]
        with tempfile.TemporaryDirectory() as directory:
            config = SimpleNamespace(evidence=Path(directory), endpoint='https://example.invalid/v1/chat/completions', key='secret-must-not-appear', model='test', attempts=1)
            error = urllib.error.HTTPError(config.endpoint, 429, 'private upstream message', {}, None)
            with patch.object(gen.urllib.request, 'urlopen', side_effect=error):
                with self.assertRaises(RuntimeError):
                    gen.request_article(card, 'en', None, config)
            log = (config.evidence / 'events.jsonl').read_text()
            self.assertIn('429', log)
            self.assertNotIn('secret-must-not-appear', log)
            self.assertNotIn('private upstream message', log)

    def test_failed_english_never_localizes(self):
        card = json.loads((gen.ROOT / 'data/cards.json').read_text())[0]
        with tempfile.TemporaryDirectory() as directory:
            config = SimpleNamespace(output=Path(directory), evidence=Path(directory))
            with patch.object(gen, 'request_article', side_effect=RuntimeError('failed')) as request:
                self.assertFalse(gen.generate_card(card, config))
                self.assertEqual(request.call_count, 1)
                self.assertEqual(request.call_args.args[1], 'en')


if __name__ == '__main__':
    unittest.main()
