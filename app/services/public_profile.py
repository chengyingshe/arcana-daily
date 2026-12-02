"""Conservative public display filtering; never rewrites stored profiles."""


def public_nickname(user, sequence=None):
    name = (user.name or "").strip()
    automatic = {(user.email or "").split("@", 1)[0].casefold(), (user.email or "").casefold()}
    for account in getattr(user, "oauth_accounts", ()):
        automatic.add((account.name or "").strip().casefold())
        automatic.add((account.email or "").split("@", 1)[0].casefold())
    # Existing schema has no explicit-name marker. Suppress automatic email/OAuth
    # defaults rather than exposing those identities as consented nicknames.
    if user.leaderboard_public and name and "@" not in name and name.casefold() not in automatic:
        return name
    return f"星尘旅人 #{sequence if sequence is not None else str(user.id)[-6:]}"
