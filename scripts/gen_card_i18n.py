#!/usr/bin/env python3
"""Generate and merge localized tarot card fields into data/cards.json.

SUB2API_KEY must be supplied in the process environment. The key is never read
from a file by this script and is never included in log output.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import random
import re
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ENDPOINT = "https://sub2api.chengying-she.top/v1/chat/completions"
MODEL = "gpt-5.6-sol"
TARGET_LANGUAGES = ("ja", "ko", "es", "fr", "de")
ALL_LANGUAGES = ("zh", "en", *TARGET_LANGUAGES)
FIELDS = ("name", "keywords", "upright", "reversed")
BATCH_SIZE = 13
MAX_CONCURRENCY = 3
MAX_ATTEMPTS = 5

LANGUAGE_NAMES = {
    "ja": "Japanese",
    "ko": "Korean",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
}

# Canonical names prevent a model from replacing established local tarot terms
# with literal translations. Minor-arcana conventions are specified in prompt.
MAJOR_NAMES = {
    "ja": ["愚者", "魔術師", "女教皇", "女帝", "皇帝", "教皇", "恋人", "戦車", "力", "隠者", "運命の輪", "正義", "吊るされた男", "死神", "節制", "悪魔", "塔", "星", "月", "太陽", "審判", "世界"],
    "ko": ["바보", "마법사", "여사제", "여제", "황제", "교황", "연인", "전차", "힘", "은둔자", "운명의 수레바퀴", "정의", "매달린 사람", "죽음", "절제", "악마", "탑", "별", "달", "태양", "심판", "세계"],
    "es": ["El Loco", "El Mago", "La Sacerdotisa", "La Emperatriz", "El Emperador", "El Hierofante", "Los Enamorados", "El Carro", "La Fuerza", "El Ermitaño", "La Rueda de la Fortuna", "La Justicia", "El Colgado", "La Muerte", "La Templanza", "El Diablo", "La Torre", "La Estrella", "La Luna", "El Sol", "El Juicio", "El Mundo"],
    "fr": ["Le Mat", "Le Bateleur", "La Papesse", "L’Impératrice", "L’Empereur", "Le Pape", "L’Amoureux", "Le Chariot", "La Force", "L’Ermite", "La Roue de Fortune", "La Justice", "Le Pendu", "L’Arcane sans nom", "Tempérance", "Le Diable", "La Maison Dieu", "L’Étoile", "La Lune", "Le Soleil", "Le Jugement", "Le Monde"],
    "de": ["Der Narr", "Der Magier", "Die Hohepriesterin", "Die Herrscherin", "Der Herrscher", "Der Hierophant", "Die Liebenden", "Der Wagen", "Die Kraft", "Der Eremit", "Das Rad des Schicksals", "Die Gerechtigkeit", "Der Gehängte", "Der Tod", "Die Mäßigkeit", "Der Teufel", "Der Turm", "Der Stern", "Der Mond", "Die Sonne", "Das Gericht", "Die Welt"],
}

PRINT_LOCK = threading.Lock()


def log(message: str) -> None:
    with PRINT_LOCK:
        print(message, flush=True)


def field_name(base: str, lang: str) -> str:
    return f"{base}_{lang}"


def nonempty_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_localized(card: dict[str, Any], lang: str) -> list[str]:
    errors: list[str] = []
    slug = card.get("slug", "<unknown>")
    for base in ("name", "upright", "reversed"):
        key = field_name(base, lang)
        if not nonempty_text(card.get(key)):
            errors.append(f"{slug}: {key} must be a non-empty string")
    key = field_name("keywords", lang)
    keywords = card.get(key)
    if not isinstance(keywords, list) or not 3 <= len(keywords) <= 4:
        errors.append(f"{slug}: {key} must be an array of 3-4 items")
    elif any(not nonempty_text(item) for item in keywords):
        errors.append(f"{slug}: {key} items must be non-empty strings")
    return errors


def validate_dataset(cards: Any, languages: tuple[str, ...] = ALL_LANGUAGES) -> list[str]:
    if not isinstance(cards, list):
        return ["cards.json root must be an array"]
    errors: list[str] = []
    if len(cards) != 78:
        errors.append(f"cards.json must contain 78 cards, found {len(cards)}")
    slugs: set[str] = set()
    for index, card in enumerate(cards):
        if not isinstance(card, dict):
            errors.append(f"card {index} must be an object")
            continue
        slug = card.get("slug")
        if not nonempty_text(slug):
            errors.append(f"card {index} has no valid slug")
        elif slug in slugs:
            errors.append(f"duplicate slug: {slug}")
        else:
            slugs.add(slug)
        for lang in languages:
            errors.extend(validate_localized(card, lang))
    return errors


def is_complete(card: dict[str, Any], lang: str) -> bool:
    return not validate_localized(card, lang)


def canonical_major_names(cards: list[dict[str, Any]], lang: str) -> dict[str, str]:
    names = MAJOR_NAMES[lang]
    result: dict[str, str] = {}
    for card in cards:
        if card.get("arcana") != "major":
            continue
        number = card.get("number")
        if not isinstance(number, int) or not 0 <= number < len(names):
            raise ValueError(f"{card.get('slug', '<unknown>')}: invalid major arcana number")
        result[card["slug"]] = names[number]
    return result


def prompt_for(cards: list[dict[str, Any]], lang: str) -> list[dict[str, str]]:
    language = LANGUAGE_NAMES[lang]
    canonical = canonical_major_names(cards, lang)
    source = []
    for card in cards:
        item = {
            "slug": card["slug"],
            "name_en": card["name_en"],
            "arcana": card["arcana"],
            "suit": card.get("suit"),
            "number": card.get("number"),
            "keywords_en": card["keywords_en"],
            "upright_en": card["upright_en"],
            "reversed_en": card["reversed_en"],
        }
        if card["slug"] in canonical:
            item["required_name"] = canonical[card["slug"]]
        source.append(item)

    system = f"""You are a professional tarot localization editor writing natural {language}.
Return strict JSON only, with this shape: {{"cards":[...]}}. Return exactly one object per input card in the same order. Each object must contain only slug, name_{lang}, keywords_{lang}, upright_{lang}, reversed_{lang}.

Rules:
- Copy slug exactly.
- name_{lang} must use the locally established Rider-Waite tarot name. If required_name is present, copy it exactly.
- For Minor Arcana use the standard local suit + rank/court naming convention, not an English name and not a word-for-word novelty. Japanese examples use ワンド/カップ/ソード/ペンタクル and エース, 2-10, ペイジ, ナイト, クイーン, キング.
- keywords_{lang} must be an array of 3 or 4 concise, distinct, non-empty {language} phrases.
- Faithfully translate and lightly adapt upright_en and reversed_en into fluent {language}. Preserve their reflective, tentative tone and practical nuance.
- Tarot is entertainment and a prompt for self-reflection. Never claim to predict a fixed future, guarantee an outcome, change luck, diagnose health, or give authoritative medical, investment, legal, or life-and-death advice. Use invitations such as “consider”, “may”, and “can highlight” in natural {language}; avoid deterministic assertions.
- Do not add markdown, commentary, divination claims, or fields not requested.
"""
    user = "Localize these cards:\n" + json.dumps(source, ensure_ascii=False, separators=(",", ":"))
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def extract_json(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("response did not contain a JSON object")
        value = json.loads(text[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("response JSON root must be an object")
    return value


def request_batch(api_key: str, cards: list[dict[str, Any]], lang: str) -> list[dict[str, Any]]:
    body = {
        "model": MODEL,
        "messages": prompt_for(cards, lang),
        "response_format": {"type": "json_object"},
        "temperature": 0.2,
        "max_tokens": 16000,
    }
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    expected_slugs = [card["slug"] for card in cards]
    canonical = canonical_major_names(cards, lang)

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            request = urllib.request.Request(
                ENDPOINT,
                data=payload,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "User-Agent": "tarot-card-i18n/1.0",
                },
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=240) as response:
                decoded = json.loads(response.read().decode("utf-8"))
            content = decoded["choices"][0]["message"]["content"]
            result = extract_json(content).get("cards")
            if not isinstance(result, list) or len(result) != len(cards):
                raise ValueError(f"expected {len(cards)} output cards")
            if [item.get("slug") for item in result if isinstance(item, dict)] != expected_slugs:
                raise ValueError("output slugs or ordering did not match input")
            for item in result:
                allowed = {"slug", *(field_name(base, lang) for base in FIELDS)}
                if set(item) != allowed:
                    raise ValueError(f"{item.get('slug', '<unknown>')}: output fields did not match schema")
                errors = validate_localized(item, lang)
                if errors:
                    raise ValueError("; ".join(errors))
                required = canonical.get(item["slug"])
                if required and item[field_name("name", lang)] != required:
                    raise ValueError(f"{item['slug']}: model did not use required canonical name")
            return result
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, KeyError, TypeError,
                json.JSONDecodeError, ValueError) as exc:
            if attempt == MAX_ATTEMPTS:
                raise RuntimeError(f"{lang} batch failed after {MAX_ATTEMPTS} attempts: {exc}") from exc
            delay = min(30.0, (2 ** (attempt - 1)) + random.random())
            log(f"{lang} batch attempt {attempt}/{MAX_ATTEMPTS} failed ({type(exc).__name__}); retrying in {delay:.1f}s")
            time.sleep(delay)
    raise AssertionError("unreachable")


def atomic_save(path: Path, cards: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(cards, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except BaseException:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
        raise


def parse_args() -> argparse.Namespace:
    default_cards = Path(__file__).resolve().parents[1] / "data" / "cards.json"
    parser = argparse.ArgumentParser(description="Generate resumable tarot card localizations")
    parser.add_argument("--cards", type=Path, default=default_cards, help="cards.json path")
    parser.add_argument("--languages", nargs="+", choices=TARGET_LANGUAGES, default=list(TARGET_LANGUAGES))
    parser.add_argument("--validate-only", action="store_true", help="validate all seven languages without API calls")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    path = args.cards.resolve()
    with path.open(encoding="utf-8") as handle:
        cards = json.load(handle)

    base_errors = validate_dataset(cards, ("zh", "en"))
    if base_errors:
        for error in base_errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1

    if args.validate_only:
        errors = validate_dataset(cards)
        if errors:
            for error in errors:
                print(f"ERROR: {error}", file=sys.stderr)
            return 1
        log("Validated 78 cards × 7 languages × 4 localized fields")
        return 0

    api_key = os.environ.get("SUB2API_KEY")
    if not api_key or not api_key.strip():
        print("ERROR: SUB2API_KEY must be set in the environment", file=sys.stderr)
        return 2

    jobs: list[tuple[str, list[dict[str, Any]]]] = []
    for lang in args.languages:
        missing = [card for card in cards if not is_complete(card, lang)]
        if not missing:
            log(f"{lang}: already complete; skipping")
            continue
        for start in range(0, len(missing), BATCH_SIZE):
            jobs.append((lang, missing[start : start + BATCH_SIZE]))
        log(f"{lang}: {len(missing)} cards missing in {len(missing[start : start + BATCH_SIZE]) if missing else 0}-card-or-smaller batches")

    if not jobs:
        errors = validate_dataset(cards)
        if errors:
            for error in errors:
                print(f"ERROR: {error}", file=sys.stderr)
            return 1
        log("All requested languages already complete; validated 78 × 7")
        return 0

    by_slug = {card["slug"]: card for card in cards}
    completed = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_CONCURRENCY) as executor:
        future_jobs = {
            executor.submit(request_batch, api_key, batch, lang): (lang, batch)
            for lang, batch in jobs
        }
        try:
            for future in concurrent.futures.as_completed(future_jobs):
                lang, batch = future_jobs[future]
                generated = future.result()
                for item in generated:
                    target = by_slug[item["slug"]]
                    for base in FIELDS:
                        target[field_name(base, lang)] = item[field_name(base, lang)]
                atomic_save(path, cards)
                completed += len(generated)
                log(f"{lang}: merged {len(generated)} cards ({completed} generated fields sets saved)")
        except BaseException:
            for future in future_jobs:
                future.cancel()
            raise

    errors = validate_dataset(cards)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    log("Success: validated 78 cards × 7 languages × 4 localized fields")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("Interrupted; completed batches were already saved", file=sys.stderr)
        raise SystemExit(130)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
