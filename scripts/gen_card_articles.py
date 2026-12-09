#!/usr/bin/env python3
"""Resumable long-form articles. Only public card text is sent to the API.

Pilot: python3 scripts/gen_card_articles.py --slugs the-fool --workers 1
Resume: python3 scripts/gen_card_articles.py --workers 8
Audit: python3 scripts/gen_card_articles.py --validate-only
Secrets are loaded in process from .env, never logged. Successful languages are
atomically checkpointed. English is generated before any of its localizations.
Length/structural checks are necessary gates, NOT an editorial quality verdict.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from gen_card_i18n import atomic_save, extract_json

ROOT = Path(__file__).resolve().parents[1]
LANGUAGES = ('en', 'zh', 'ja', 'ko', 'es', 'fr', 'de')
NAMES = dict(en='English', zh='Simplified Chinese', ja='Japanese', ko='Korean', es='Spanish', fr='French', de='German')
SECTIONS = ('overview', 'upright', 'reversed', 'love', 'career', 'money', 'yes_no', 'symbolism')
LOCK = threading.Lock()


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def public_source(card):
    return {k: card[k] for k in ('name_en', 'arcana', 'suit', 'number', 'keywords_en', 'upright_en', 'reversed_en')}


def metrics(article, lang):
    sections = article.get('sections', {}) if isinstance(article, dict) else {}
    texts = [v.get('body', '') for v in sections.values() if isinstance(v, dict)] if isinstance(sections, dict) else []
    text = '\n'.join(t for t in texts if isinstance(t, str))
    return {'words': len(re.findall(r"[^\W_]+(?:[’'-][^\W_]+)*", text, re.UNICODE)),
            'cjk_characters': len(re.findall(r'[㐀-鿿]', text)),
            'nonspace_characters': len(re.sub(r'\s', '', text)),
            'section_count': len(sections) if isinstance(sections, dict) else 0}


def validate(article, lang):
    errors = []
    if lang not in LANGUAGES:
        return ['unknown language']
    if not isinstance(article, dict) or set(article) != {'title', 'sections'}:
        return ['article requires exactly title and sections']
    if not isinstance(article['title'], str) or not article['title'].strip():
        errors.append('title missing')
    sections = article['sections']
    if not isinstance(sections, dict) or set(sections) != set(SECTIONS):
        return errors + ['exactly eight named sections required']
    bodies = []
    for key in SECTIONS:
        value = sections[key]
        if not isinstance(value, dict) or set(value) != {'heading', 'body'} or any(not isinstance(value[k], str) or not value[k].strip() for k in ('heading', 'body')):
            errors.append(key + ': heading/body required')
            continue
        body = value['body']
        bodies.append(body)
        if len(body) < 100:
            errors.append(key + ': section too short')
        if re.search(r'<[^>]+>|```|\b(?:TODO|TBD)\b', body) or re.search(r'\blorem ipsum\b', body, re.I):
            errors.append(key + ': markup or placeholder')
    if len(set(bodies)) != len(bodies):
        errors.append('duplicate section body')
    counts = metrics(article, lang)
    if lang in ('en', 'es', 'fr', 'de') and not 600 <= counts['words'] <= 1000:
        errors.append(f"word count {counts['words']} outside 600–1000")
    if lang == 'zh' and not 900 <= counts['cjk_characters'] <= 1500:
        errors.append(f"Chinese characters {counts['cjk_characters']} outside 900–1500")
    # Japanese and Korean use different segmentation: these are broad safeguards
    # for equivalent information, not a claim of a word-count conversion formula.
    if lang == 'ja' and not 1800 <= counts['nonspace_characters'] <= 4200:
        errors.append(f"Japanese characters {counts['nonspace_characters']} outside 1800–4200")
    if lang == 'ko' and not 2200 <= counts['nonspace_characters'] <= 5200:
        errors.append(f"Korean characters {counts['nonspace_characters']} outside 2200–5200")
    if lang in ('en', 'es', 'fr', 'de') and counts['cjk_characters'] > 20:
        errors.append('unexpected CJK prose in Latin-script localization')
    if lang in ('zh', 'ja', 'ko'):
        allowed_latin = {'rider', 'waite', 'smith', 'rws', 'tora', 'taro', 'rota', 'torah', 'tarot',
                         'iii', 'vii', 'viii', 'xii', 'xiii', 'xiv', 'xvi', 'xvii', 'xviii', 'xix', 'xxi',
                         'yod', 'mvp', 'poc', 'sns', 'roi', 'it', 'cv'}
        leaked = sorted({token for token in re.findall(r'[A-Za-z]{3,}', '\n'.join(bodies))
                         if token.lower() not in allowed_latin})
        if leaked:
            errors.append('unexpected Latin words requiring localization review: ' + ', '.join(leaked))
    if lang == 'ja' and len(re.findall(r'[぀-ヿ]', '\n'.join(bodies))) < 100:
        errors.append('Japanese script missing')
    if lang == 'ko' and len(re.findall(r'[가-힯]', '\n'.join(bodies))) < 500:
        errors.append('Korean script missing')
    return errors


def messages(card, lang, english=None, feedback=None):
    length = {'zh': '900–1500 Chinese Han characters, aim 1200–1350',
              'ja': '1800–4200 non-whitespace characters, aim 3000',
              'ko': '2200–5200 non-whitespace characters, aim 3500'}.get(lang, '600–1000 words, aim 760–850')
    system = f'''You are an expert Rider–Waite–Smith tarot writer and native {NAMES[lang]} literary editor.
Write an original, useful, card-specific article in natural {NAMES[lang]}. Return strict JSON only:
{{"title":"localized card name and meaning","sections":{{"overview":{{"heading":"localized heading","body":"prose"}},"upright":{{"heading":"...","body":"..."}},"reversed":{{"heading":"...","body":"..."}},"love":{{"heading":"...","body":"..."}},"career":{{"heading":"...","body":"..."}},"money":{{"heading":"...","body":"..."}},"yes_no":{{"heading":"...","body":"..."}},"symbolism":{{"heading":"...","body":"..."}}}}}}
Body text total must be {length}; headings do not count. Eight substantial sections, no FAQ or padding. Use concrete, distinct observations that could not merely swap another card name. Explain upright and reversed nuances, love for singles/partners without mind-reading, career dynamics, money habits without investment recommendations, and a conditional yes/no tendency without guarantees. In symbolism, discuss at least three actual visible Rider–Waite–Smith motifs, distinguish depiction from interpretation, and do not invent objects. Suit and rank distinctions matter for minor arcana. Reverse meanings are not automatic opposites. Include practical reflection tied to THIS card, not repetitive generic disclaimers. No predictions of death, illness, guaranteed wealth, destiny or someone else's thoughts; tarot is reflection/entertainment, not evidence or professional advice. Death is transition, never a prediction of literal death (do not say 'rarely' or 'usually not'); difficult cards do not justify abuse or dangerous conduct. For the Devil, clearly acknowledge external coercion and structural constraints: being trapped is not a personal moral failure, and regaining options may require support. Do not frame abuse or addiction as a simple choice. No claims about a website, product, user or service. No HTML, markdown, lists of keywords or invented citations.
For localization, preserve every section's key interpretations, specific examples and imagery from the English source, using idiomatic local tarot vocabulary and syntax. Condense Chinese wording without dropping key points. Do not add unrelated interpretations to reach length. Required local name must be respected. Review accuracy and edit repetition internally before returning JSON.'''
    source = {'card': public_source(card), 'required_local_name': card['name_' + lang]}
    if english:
        source['english_article_to_localize'] = english
    if feedback:
        source['previous_attempt_validation_errors'] = feedback
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': json.dumps(source, ensure_ascii=False)}]


def request_article(card, lang, english, config):
    feedback = None
    for attempt in range(config.attempts):
        payload = json.dumps({'model': config.model, 'messages': messages(card, lang, english, feedback),
                              'response_format': {'type': 'json_object'}, 'temperature': 0.45,
                              'max_tokens': 10000}, ensure_ascii=False).encode()
        try:
            req = urllib.request.Request(config.endpoint, data=payload, headers={
                'Authorization': 'Bearer ' + config.key, 'Content-Type': 'application/json',
                'User-Agent': 'content-editor/1.0'}, method='POST')
            with urllib.request.urlopen(req, timeout=300) as response:
                result = json.loads(response.read().decode())
            choice = result['choices'][0]
            if choice.get('finish_reason') == 'length':
                raise ValueError('truncated response')
            article = extract_json(choice['message']['content'])
            feedback = validate(article, lang)
            if not feedback:
                return article
            event(config, card['slug'], lang, 'validation_retry', errors=feedback)
        except urllib.error.HTTPError as exc:
            # Do not print response body, URL, headers, exception repr or secrets.
            event(config, card['slug'], lang, 'http_error', http_status=exc.code, attempt=attempt + 1)
            if exc.code in (401, 403):
                raise RuntimeError('API authentication/authorization rejected') from None
        except Exception as exc:
            event(config, card['slug'], lang, 'request_error', error_type=type(exc).__name__, attempt=attempt + 1)
        if attempt + 1 < config.attempts:
            time.sleep(min(20, 2 ** attempt))
    raise RuntimeError('attempts exhausted; see sanitized event log')


def event(config, slug, lang, status, **extra):
    record = dict(time=stamp(), slug=slug, language=lang, status=status, **extra)
    with LOCK:
        with (config.evidence / 'events.jsonl').open('a') as f:
            f.write(json.dumps(record, ensure_ascii=False) + '\n')
        print(f'{slug} {lang}: {status}', flush=True)


def generate_card(card, config):
    path = config.output / (card['slug'] + '.json')
    doc = json.loads(path.read_text()) if path.exists() else {
        'schema_version': 1, 'slug': card['slug'], 'source_sha256': digest(public_source(card)), 'languages': {}}
    if doc.get('source_sha256') != digest(public_source(card)):
        event(config, card['slug'], '*', 'source_changed_regenerating')
        doc = {'schema_version': 1, 'slug': card['slug'], 'source_sha256': digest(public_source(card)), 'languages': {}}
    # If English must be regenerated, previous translations no longer have a
    # trustworthy equivalent source and must not be silently reused.
    if validate(doc['languages'].get('en'), 'en'):
        doc['languages'] = {}
        if path.exists():
            atomic_save(path, doc)
    failed = False
    for lang in LANGUAGES:
        existing = doc['languages'].get(lang)
        if existing and not validate(existing, lang):
            continue
        try:
            article = request_article(card, lang, doc['languages'].get('en'), config)
            # Preserve editorial changes to already saved languages made while
            # a slow API request was in flight. One worker owns each card.
            if path.exists():
                latest = json.loads(path.read_text())
                if latest.get('source_sha256') == doc['source_sha256']:
                    doc['languages'].update(latest.get('languages', {}))
            doc['languages'][lang] = article
            doc['updated_at'] = stamp()
            atomic_save(path, doc)
            event(config, card['slug'], lang, 'saved', **metrics(article, lang))
        except Exception as exc:
            event(config, card['slug'], lang, 'failed', error_type=type(exc).__name__)
            failed = True
            if lang == 'en':
                break
    atomic_save(config.evidence / 'cards' / (card['slug'] + '.json'), {
        'slug': card['slug'], 'checked_at': stamp(),
        'statistics': [dict(language=lang, **metrics(doc['languages'].get(lang, {}), lang),
                            errors=validate(doc['languages'].get(lang, {}), lang)) for lang in LANGUAGES],
        'quality_note': 'Length and schema gates only; editorial review is separate.'})
    return not failed


def audit(cards, config):
    rows, errors, hashes = [], [], {}
    english_shingles = {}
    expected = {c['slug'] for c in cards}
    if not config.slugs:
        for path in config.output.glob('*.json'):
            if path.stem not in expected:
                errors.append(path.name + ': unknown slug')
    for card in cards:
        path = config.output / (card['slug'] + '.json')
        try:
            doc = json.loads(path.read_text())
        except (OSError, ValueError):
            doc = {}
        if doc.get('slug') != card['slug'] or doc.get('schema_version') != 1:
            errors.append(card['slug'] + ': missing/invalid document identity')
        if doc.get('source_sha256') != digest(public_source(card)):
            errors.append(card['slug'] + ': stale source')
        if set(doc.get('languages', {})) != set(LANGUAGES):
            errors.append(card['slug'] + ': requires all seven languages')
        for lang in LANGUAGES:
            article = doc.get('languages', {}).get(lang, {})
            problems = validate(article, lang)
            section_values = article.get('sections', {}) if isinstance(article, dict) else {}
            for key, value in (section_values.items() if isinstance(section_values, dict) else []):
                if isinstance(value, dict) and isinstance(value.get('body'), str):
                    h = digest(value['body'])
                    if h in hashes:
                        problems.append('exact duplicate section across articles: ' + hashes[h])
                    hashes[h] = card['slug'] + '/' + lang + '/' + key
            if lang == 'en' and isinstance(section_values, dict):
                words = re.findall(r"[^\W_]+", ' '.join(
                    value.get('body', '') for value in section_values.values()
                    if isinstance(value, dict) and isinstance(value.get('body'), str)).lower())
                english_shingles[card['slug']] = {tuple(words[i:i + 5]) for i in range(max(0, len(words) - 4))}
            row = dict(slug=card['slug'], language=lang, **metrics(article, lang), errors=problems)
            rows.append(row)
            errors.extend(f"{card['slug']}/{lang}: {e}" for e in problems)
        atomic_save(config.evidence / 'cards' / (card['slug'] + '.json'), {
            'slug': card['slug'], 'checked_at': stamp(),
            'statistics': rows[-len(LANGUAGES):],
            'quality_note': 'Length and schema gates only; editorial review is separate.'})
    similarity = []
    slugs = sorted(english_shingles)
    for i, left in enumerate(slugs):
        for right in slugs[i + 1:]:
            a, b = english_shingles[left], english_shingles[right]
            score = len(a & b) / len(a | b) if a or b else 0
            similarity.append({'left': left, 'right': right, 'five_word_jaccard': round(score, 4)})
            if score > 0.3:
                errors.append(f'{left}/{right}: high English phrase overlap requires editorial review')
    atomic_save(config.evidence / ('pilot-similarity.json' if config.slugs else 'similarity.json'), {
        'metric': 'Jaccard similarity of English five-word shingles',
        'top_pairs': sorted(similarity, key=lambda item: item['five_word_jaccard'], reverse=True)[:30],
        'limitation': 'Low overlap does not prove original ideas or semantic quality; high overlap flags review.'})
    length_summary = {}
    for lang in LANGUAGES:
        measure = 'cjk_characters' if lang == 'zh' else 'nonspace_characters' if lang in ('ja', 'ko') else 'words'
        values = sorted(row[measure] for row in rows if row['language'] == lang and not row['errors'])
        length_summary[lang] = {'measure': measure, 'valid_articles': len(values),
                                'min': min(values) if values else None,
                                'median': values[len(values) // 2] if values else None,
                                'max': max(values) if values else None}
    report = {'checked_at': stamp(), 'validator_version': 1, 'length_summary': length_summary, 'cards': len(cards), 'expected_articles': len(cards) * 7,
              'valid_articles': sum(not r['errors'] for r in rows), 'errors': errors, 'statistics': rows,
              'editorial_note': 'Automated structure/length/duplicate checks do not establish semantic accuracy, naturalness or equivalence. See separate sampled editorial review.'}
    atomic_save(config.evidence / ('pilot-statistics.json' if config.slugs else 'statistics.json'), report)
    print(json.dumps({k: report[k] for k in ('cards', 'expected_articles', 'valid_articles')}) , flush=True)
    return not errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--slugs', nargs='+')
    parser.add_argument('--workers', type=int, default=12)
    parser.add_argument('--attempts', type=int, default=4)
    parser.add_argument('--model', default='gpt-5.6-sol')
    parser.add_argument('--output', type=Path, default=ROOT / 'data/card_articles')
    parser.add_argument('--evidence', type=Path, default=Path('/home/ubuntu/tarot-v211-evidence/round3/content'))
    parser.add_argument('--validate-only', action='store_true')
    args = parser.parse_args()
    args.evidence.mkdir(parents=True, exist_ok=True)
    args.output.mkdir(parents=True, exist_ok=True)
    cards = json.loads((ROOT / 'data/cards.json').read_text())
    if len(cards) != 78 or len({c['slug'] for c in cards}) != 78:
        parser.error('source must contain 78 unique cards')
    if args.slugs:
        if set(args.slugs) - {c['slug'] for c in cards}:
            parser.error('unknown slug')
        cards = [c for c in cards if c['slug'] in args.slugs]
    if args.validate_only:
        return 0 if audit(cards, args) else 1
    load_dotenv(ROOT / '.env', override=False)
    args.key = os.environ.get('SUB2API_KEY', '')
    base = os.environ.get('SUB2API_BASE_URL', '').rstrip('/')
    args.endpoint = base if base.endswith('/chat/completions') else base + ('/chat/completions' if base.endswith('/v1') else '/v1/chat/completions')
    if not args.key or not base or not base.startswith('https://'):
        print('ERROR: require SUB2API_KEY and HTTPS SUB2API_BASE_URL in environment/.env')
        return 2
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(args.workers, 16))) as pool:
        futures = [pool.submit(generate_card, c, args) for c in cards]
        for future in concurrent.futures.as_completed(futures):
            try:
                future.result()
            except Exception as exc:
                print('Card worker failed: ' + type(exc).__name__, flush=True)
    return 0 if audit(cards, args) else 1


if __name__ == '__main__':
    raise SystemExit(main())
