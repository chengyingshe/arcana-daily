import importlib.util
import json
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("draw_engine", ROOT / "app/services/draw_engine.py")
draw_engine = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = draw_engine
assert spec.loader
spec.loader.exec_module(draw_engine)
DrawContext = draw_engine.DrawContext
HMACRandom = draw_engine.HMACRandom
PityState = draw_engine.PityState
ThemeResult = draw_engine.ThemeResult
choose_card = draw_engine.choose_card
fallback_themes = draw_engine.fallback_themes
genesis_probability = draw_engine.genesis_probability
rarity_weights = draw_engine.rarity_weights
resonance = draw_engine.resonance
roll_foil = draw_engine.roll_foil
roll_genesis = draw_engine.roll_genesis
roll_rarity = draw_engine.roll_rarity


class DrawEngineTests(unittest.TestCase):
    def context(self, sequence=1, **kw):
        return DrawContext("user-1", "spread", "2026-12-02", sequence, **kw)

    def test_20000_rarity_distribution(self):
        counts = Counter()
        for sequence in range(20_000):
            context = self.context(sequence)
            counts[roll_rarity(HMACRandom("distribution", context), PityState(), context)] += 1
        expected = rarity_weights()
        total_weight = sum(expected.values())
        for rarity, weight in expected.items():
            actual = counts[rarity] / 20_000
            normalized_expected = weight / total_weight
            self.assertLess(abs(actual - normalized_expected), 0.005, (rarity, actual, normalized_expected))

    def test_hmac_same_input_same_outcome(self):
        context = self.context(42)
        first = HMACRandom("secret", context)
        second = HMACRandom("secret", context)
        self.assertEqual([first.random(x) for x in range(12)], [second.random(x) for x in range(12)])
        self.assertEqual(
            roll_rarity(first, PityState(), context),
            roll_rarity(second, PityState(), context),
        )

    def test_resonance_increases_matching_card_selection(self):
        cards = [
            {"slug": "career", "rarity": "common", "themes": ["事业"]},
            {"slug": "other", "rarity": "common", "themes": ["家庭"]},
        ]
        plain = Counter()
        resonant = Counter()
        for sequence in range(5_000):
            rng = HMACRandom("resonance", self.context(sequence))
            plain[choose_card(rng, cards, "common")[0]["slug"]] += 1
            resonant[choose_card(rng, cards, "common", ThemeResult(("事业",)))[0]["slug"]] += 1
        self.assertGreater(resonant["career"] / 5000, plain["career"] / 5000 + 0.10)
        multiplier, matches = resonance(cards[0], ThemeResult(("事业",)))
        self.assertEqual((multiplier, matches), (1.8, ("事业",)))
        self.assertEqual(fallback_themes("I worry about my career project").themes, ("事业", "焦虑安抚"))

    def test_hard_pity_forces_rare_and_epic(self):
        rank = {"common": 0, "uncommon": 1, "rare": 2, "epic": 3, "legendary": 4, "hidden": 5}
        for sequence in range(500):
            context = self.context(sequence)
            rng = HMACRandom("pity", context)
            self.assertGreaterEqual(rank[roll_rarity(rng, PityState(since_rare=20), context)], rank["rare"])
            self.assertGreaterEqual(rank[roll_rarity(rng, PityState(since_epic=60), context)], rank["epic"])
        pro = self.context(2, is_pro=True)
        self.assertGreaterEqual(rank[roll_rarity(HMACRandom("pity", pro), PityState(since_rare=12), pro)], rank["rare"])

    def test_genesis_probability_grows_and_caps(self):
        self.assertAlmostEqual(genesis_probability(0), 0.001)
        self.assertAlmostEqual(genesis_probability(10), 0.003)
        self.assertEqual(genesis_probability(1_000_000), 0.02)
        self.assertEqual(genesis_probability(1_000_000, is_pro=True), 0.02)
        context = self.context(9)
        rng1 = HMACRandom("genesis", context)
        rng2 = HMACRandom("genesis", context)
        self.assertEqual(roll_genesis(rng1, PityState(since_genesis=30), context), roll_genesis(rng2, PityState(since_genesis=30), context))

    def test_foil_rates(self):
        free = pro = 0
        trials = 20_000
        for sequence in range(trials):
            context = self.context(sequence)
            free += roll_foil(HMACRandom("foil", context))
            pro_context = self.context(sequence, is_pro=True)
            pro += roll_foil(HMACRandom("foil", pro_context), is_pro=True)
        self.assertLess(abs(free / trials - 0.10), 0.01)
        self.assertLess(abs(pro / trials - 0.20), 0.015)

    def test_cards_have_exact_required_assignments(self):
        cards = json.loads((ROOT / "data/cards.json").read_text())
        self.assertEqual(len(cards), 78)
        for card in cards:
            self.assertTrue(1 <= len(card["themes"]) <= 3)
        major = Counter(c["rarity"] for c in cards if c["arcana"] == "major")
        court = Counter(c["rarity"] for c in cards if c["arcana"] == "minor" and c["number"] >= 11)
        numerals = Counter(c["rarity"] for c in cards if c["arcana"] == "minor" and c["number"] <= 10)
        self.assertEqual(major, {"legendary": 4, "epic": 8, "rare": 10})
        self.assertEqual(court, {"rare": 8, "uncommon": 8})
        self.assertEqual(numerals, {"uncommon": 16, "common": 24})


class PlanOddsTests(unittest.TestCase):
    def test_table_totals_and_every_boundary(self):
        class Probe:
            def __init__(self, value): self.value = value
            def random(self, step): return self.value

        for pro, expected in ((False, (620, 240, 90, 35, 10, 4)),
                              (True, (450, 300, 150, 65, 25, 10))):
            with self.subTest(pro=pro):
                weights = rarity_weights(is_pro=pro)
                self.assertEqual(tuple(round(w * 1000) for w in weights.values()), expected)
                total = sum(weights.values())
                self.assertAlmostEqual(total, 1.0 if pro else 0.999)
                self.assertAlmostEqual(sum(w / total for w in weights.values()), 1.0)
                ctx = DrawContext('fixture', 'daily', '2026-12-10', 1, is_pro=pro)
                cutoff = 0
                rarities = list(weights)
                self.assertEqual(roll_rarity(Probe(0), PityState(), ctx), rarities[0])
                for i, weight in enumerate(expected[:-1]):
                    cutoff += weight
                    for delta, index in ((-1e-12, i), (1e-12, i + 1)):
                        self.assertEqual(roll_rarity(Probe(cutoff / sum(expected) + delta), PityState(), ctx), rarities[index])
                self.assertEqual(roll_rarity(Probe(1 - 1e-12), PityState(), ctx), rarities[-1])

    def test_same_seed_differs_by_mapping_and_both_distributions(self):
        trials = 80_000
        counts = [Counter(), Counter()]
        different = 0
        for i in range(trials):
            contexts = [DrawContext(f'fixture-{i}', 'daily', '2026-12-10', 1, is_pro=p) for p in (False, True)]
            rngs = [HMACRandom('fixed-fixture', ctx) for ctx in contexts]
            self.assertEqual(rngs[0].random('rarity'), rngs[1].random('rarity'))
            selected = [roll_rarity(rng, PityState(), ctx) for rng, ctx in zip(rngs, contexts)]
            different += selected[0] != selected[1]
            for bucket, result in zip(counts, selected): bucket[result] += 1
        self.assertGreater(different, 15_000)
        for pro, bucket in enumerate(counts):
            weights = rarity_weights(is_pro=bool(pro))
            for tier, weight in weights.items():
                self.assertLess(abs(bucket[tier] / trials - weight / sum(weights.values())), 0.006)


if __name__ == "__main__":
    unittest.main()
