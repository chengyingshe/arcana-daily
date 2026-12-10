"""Deterministic, auditable draw primitives for Tarot v2.8.

This module deliberately has no database dependencies. Callers allocate the atomic
(user, local_date, kind) sequence and persist returned outcomes/counters.
"""
from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

RARITIES = ("common", "uncommon", "rare", "epic", "legendary", "hidden")
RARITY_PROBABILITIES: Mapping[str, float] = {
    "common": 0.62,
    "uncommon": 0.24,
    "rare": 0.09,
    "epic": 0.035,
    "legendary": 0.01,
    "hidden": 0.004,
}
PRO_RARITY_PROBABILITIES: Mapping[str, float] = {
    "common": 0.45, "uncommon": 0.30, "rare": 0.15,
    "epic": 0.065, "legendary": 0.025, "hidden": 0.01,
}
FREE_ODDS_TABLE = "free-v1"
PRO_ODDS_TABLE = "pro-v1"


def odds_table(is_pro: bool) -> str:
    return PRO_ODDS_TABLE if is_pro else FREE_ODDS_TABLE


DISCOVERED_RARITY_PROBABILITIES: Mapping[str, float] = {
    "common": 0.55, "uncommon": 0.25, "rare": 0.12,
    "epic": 0.06, "legendary": 0.02,
}
THEMES = frozenset({
    "事业", "金钱", "感情", "家庭", "健康", "学业", "人际", "自我成长",
    "旅行", "抉择", "焦虑安抚", "庆祝",
})

# Kept intentionally small and deterministic: this is the non-blocking fallback
# when the lightweight LLM extractor is unavailable.
KEYWORDS: Mapping[str, tuple[str, ...]] = {
    "事业": ("工作", "事业", "职业", "升职", "项目", "job", "work", "career", "project"),
    "金钱": ("钱", "收入", "工资", "财务", "投资", "money", "finance", "salary", "budget"),
    "感情": ("爱情", "恋爱", "伴侣", "分手", "love", "romance", "partner", "relationship"),
    "家庭": ("家庭", "家人", "父母", "孩子", "family", "parent", "child", "home"),
    "健康": ("健康", "身体", "睡眠", "运动", "health", "body", "sleep", "exercise"),
    "学业": ("学习", "考试", "学校", "论文", "study", "exam", "school", "college"),
    "人际": ("朋友", "同事", "社交", "沟通", "friend", "social", "colleague", "communication"),
    "自我成长": ("成长", "改变", "目标", "自信", "growth", "change", "purpose", "confidence"),
    "旅行": ("旅行", "出差", "旅程", "远方", "travel", "trip", "journey", "abroad"),
    "抉择": ("选择", "决定", "纠结", "怎么办", "choose", "choice", "decide", "decision"),
    "焦虑安抚": ("焦虑", "担心", "害怕", "压力", "anxious", "anxiety", "worry", "stress", "afraid"),
    "庆祝": ("庆祝", "成功", "获奖", "生日", "celebrate", "success", "win", "birthday"),
}
ANXIETY_WORDS = KEYWORDS["焦虑安抚"]


@dataclass(frozen=True)
class DrawContext:
    user_key: str
    kind: str
    local_date: str
    sequence: int
    is_pro: bool = False
    resonance_cap: float = 3.0
    hidden_complete: bool = False
    hidden_boost: float = 1.0


@dataclass(frozen=True)
class PityState:
    since_rare: int = 0
    since_epic: int = 0
    since_genesis: int = 0


@dataclass(frozen=True)
class ThemeResult:
    themes: tuple[str, ...]
    emotion: str | None = None


@dataclass(frozen=True)
class DrawResult:
    card: Mapping
    rarity: str
    foil: bool
    resonance_multiplier: float
    resonance_themes: tuple[str, ...]


class HMACRandom:
    """Random-access HMAC stream; retries using the same context are identical."""

    def __init__(self, secret: str | bytes, context: DrawContext):
        self.secret = secret.encode() if isinstance(secret, str) else secret
        self.prefix = "|".join((
            context.user_key, context.kind, context.local_date, str(context.sequence)
        )).encode()

    def random(self, step: str | int) -> float:
        digest = hmac.new(self.secret, self.prefix + b"|" + str(step).encode(), hashlib.sha256).digest()
        return int.from_bytes(digest[:8], "big") / 2**64


def weighted_roll(value: float, weights: Mapping[str, float]) -> str:
    total = sum(max(0.0, v) for v in weights.values())
    if total <= 0:
        raise ValueError("at least one positive weight is required")
    target = value * total
    cumulative = 0.0
    last = ""
    for key, weight in weights.items():
        if weight <= 0:
            continue
        last = key
        cumulative += weight
        if target < cumulative:
            return key
    return last  # protects against floating-point rounding at the upper boundary


def rarity_weights(*, is_pro: bool = False, hidden_complete: bool = False, hidden_boost: float = 1.0) -> dict[str, float]:
    weights = dict(PRO_RARITY_PROBABILITIES if is_pro else RARITY_PROBABILITIES)
    weights["hidden"] *= max(0.0, hidden_boost)
    if hidden_complete:
        weights["epic"] += weights.pop("hidden")
    return weights


def roll_rarity(rng: HMACRandom, pity: PityState, context: DrawContext, step: str = "rarity") -> str:
    weights = rarity_weights(is_pro=context.is_pro, hidden_complete=context.hidden_complete, hidden_boost=context.hidden_boost)
    epic_threshold = 40 if context.is_pro else 60
    rare_threshold = 12 if context.is_pro else 20
    if pity.since_epic >= epic_threshold:
        allowed = {k: v for k, v in weights.items() if k in ("epic", "legendary", "hidden")}
    elif pity.since_rare >= rare_threshold:
        allowed = {k: v for k, v in weights.items() if k in ("rare", "epic", "legendary", "hidden")}
    else:
        allowed = weights
    return weighted_roll(rng.random(step), allowed)


def genesis_probability(since_genesis: int, *, is_pro: bool = False, multiplier: float = 1.0) -> float:
    growth = 0.0004 if is_pro else 0.0002
    probability = 0.001 + max(0, since_genesis) * growth
    if is_pro:
        probability *= 1.5
    return min(0.02, probability * max(0.0, multiplier))


def roll_genesis(rng: HMACRandom, pity: PityState, context: DrawContext, *, multiplier: float = 1.0) -> bool:
    return rng.random("genesis") < genesis_probability(
        pity.since_genesis, is_pro=context.is_pro, multiplier=multiplier
    )


def roll_foil(rng: HMACRandom, *, is_pro: bool = False, step: str = "foil") -> bool:
    return rng.random(step) < (0.20 if is_pro else 0.10)


def fallback_themes(text: str | None) -> ThemeResult:
    haystack = (text or "").casefold()
    scored: list[tuple[int, int, str]] = []
    for order, (theme, words) in enumerate(KEYWORDS.items()):
        score = sum(haystack.count(word.casefold()) for word in words)
        if score:
            scored.append((-score, order, theme))
    themes = tuple(item[2] for item in sorted(scored)[:3])
    anxious = any(word.casefold() in haystack for word in ANXIETY_WORDS)
    return ThemeResult(themes, "anxiety" if anxious else None)


def normalize_theme_result(themes: Iterable[str] = (), emotion: str | None = None) -> ThemeResult:
    unique: list[str] = []
    for theme in themes:
        if theme in THEMES and theme not in unique:
            unique.append(theme)
    return ThemeResult(tuple(unique[:3]), emotion)


def resonance(card: Mapping, extracted: ThemeResult, *, cap: float = 3.0) -> tuple[float, tuple[str, ...]]:
    card_themes = set(card.get("themes") or ())
    matches = tuple(theme for theme in extracted.themes if theme in card_themes)
    multiplier = 1.8 ** len(matches)
    if extracted.emotion in {"anxiety", "anxious", "焦虑"} and "焦虑安抚" in card_themes:
        multiplier *= 1.5
    return min(max(1.0, cap), multiplier), matches


def choose_card(
    rng: HMACRandom,
    cards: Sequence[Mapping],
    rarity: str,
    extracted: ThemeResult = ThemeResult(()),
    *,
    cap: float = 3.0,
    excluded_slugs: Iterable[str] = (),
    step: str = "card",
) -> tuple[Mapping, float, tuple[str, ...]]:
    excluded = set(excluded_slugs)
    pool = [c for c in cards if c.get("rarity") == rarity and c.get("slug") not in excluded and c.get("active", True)]
    if not pool:
        raise LookupError(f"no available cards for rarity {rarity}")
    resonance_data = [resonance(card, extracted, cap=cap) for card in pool]
    index = weighted_roll(rng.random(step), {str(i): value[0] for i, value in enumerate(resonance_data)})
    selected = int(index)
    return pool[selected], resonance_data[selected][0], resonance_data[selected][1]


def draw(
    secret: str | bytes,
    context: DrawContext,
    pity: PityState,
    cards: Sequence[Mapping],
    extracted: ThemeResult = ThemeResult(()),
    *,
    excluded_slugs: Iterable[str] = (),
) -> DrawResult:
    rng = HMACRandom(secret, context)
    rarity = roll_rarity(rng, pity, context)
    card, multiplier, matches = choose_card(
        rng, cards, rarity, extracted, cap=context.resonance_cap,
        excluded_slugs=excluded_slugs,
    )
    return DrawResult(card, rarity, roll_foil(rng, is_pro=context.is_pro), multiplier, matches)


def next_pity(pity: PityState, *, rarity: str, genesis_triggered: bool, genesis_denied_by_cap: bool = False) -> PityState:
    rank = {name: i for i, name in enumerate(RARITIES)}
    return PityState(
        since_rare=0 if rank[rarity] >= rank["rare"] else pity.since_rare + 1,
        since_epic=0 if rank[rarity] >= rank["epic"] else pity.since_epic + 1,
        # A cap denial explicitly retains pity for the next Shanghai day.
        since_genesis=(pity.since_genesis + 1 if genesis_denied_by_cap else 0 if genesis_triggered else pity.since_genesis + 1),
    )
