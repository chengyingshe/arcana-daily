from datetime import datetime, timezone
from types import SimpleNamespace

from app.services.progression_service import card_points


def test_collection_score_weights_and_foil_rounding():
    assert card_points("common") == 1
    assert card_points("common", True) == 2
    assert card_points("uncommon", True) == 5
    assert card_points("rare", True) == 12
    assert card_points("epic", True) == 30
    assert card_points("legendary", True) == 75
    assert card_points("hidden", True) == 180


def test_duplicate_count_does_not_change_card_score():
    card = SimpleNamespace(card_slug="the-fool", count=99, foil_count=0)
    assert card_points("legendary", card.foil_count > 0) == 50


def test_foil_is_counted_only_once_per_card():
    first = SimpleNamespace(card_slug="the-fool", count=2, foil_count=1)
    many = SimpleNamespace(card_slug="the-fool", count=20, foil_count=8)
    assert card_points("legendary", first.foil_count > 0) == 75
    assert card_points("legendary", many.foil_count > 0) == 75
