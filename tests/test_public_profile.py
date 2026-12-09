from types import SimpleNamespace
from app.services.public_profile import public_nickname


def user(name, public=True, accounts=()):
    return SimpleNamespace(id='stable-123456', email='private.person@example.test', name=name, leaderboard_public=public, oauth_accounts=accounts)


def test_email_default_never_public():
    assert public_nickname(user('private.person'), 42) == 'Stardust traveler #42'
    assert public_nickname(user('private.person@example.test'), 42) == 'Stardust traveler #42'


def test_custom_nickname_and_opt_out():
    assert public_nickname(user('Moon Reader'), 42) == 'Moon Reader'
    assert public_nickname(user('Moon Reader', False), 42) == 'Stardust traveler #42'


def test_oauth_default_and_stable_fallback():
    account = SimpleNamespace(name='Provider Name', email='other@example.test')
    assert public_nickname(user('Provider Name', accounts=[account])) == 'Stardust traveler #123456'


def test_localized_default_does_not_change_custom_names():
    assert public_nickname(user("private.person"), 42, "ko") == "별가루 여행자 #42"
    assert public_nickname(user("Moon Reader"), 42, "ko") == "Moon Reader"
