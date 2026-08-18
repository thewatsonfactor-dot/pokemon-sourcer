"""Shared search terms used by all platform scrapers.

Single source of truth — import this instead of duplicating terms.
Keywords sourced from Evan's expertise on what to look for.
"""

from __future__ import annotations

SEARCH_TERMS: list[str] = [
    # ── Core terms ────────────────────────────────────────────────────
    "pokemon cards",
    "pokemon collection",
    "pokemon lot",
    "pokemon binder",
    "pokemon holos",
    "pokemon TCG",
    "pokemon",
    # ── Type / rarity keywords ────────────────────────────────────────
    "pokemon 1st edition",
    "pokemon shadowless",
    "pokemon holo",
    "pokemon reverse holo",
    "pokemon stamped",
    "pokemon promo",
    "pokemon e-reader",
    # ── WOTC era sets (1999-2003) ─────────────────────────────────────
    "pokemon base set",
    "pokemon base set 2",
    "pokemon jungle",
    "pokemon fossil",
    "pokemon team rocket",
    "pokemon gym heroes",
    "pokemon gym challenge",
    "pokemon legendary collection",
    "pokemon expedition",
    "pokemon aquapolis",
    "pokemon skyridge",
    # ── Mid era / Ex sets ─────────────────────────────────────────────
    "pokemon ruby sapphire",
    "pokemon sandstorm",
    "pokemon team rocket returns",
    "pokemon ex deoxys",
    "pokemon ex emerald",
    "pokemon ex dragon",
    "pokemon holon phantoms",
    "pokemon crystal guardians",
    "pokemon power keepers",
    "pokemon pop series",
    # ── Era / brand keywords ──────────────────────────────────────────
    "WOTC pokemon",
    "wizards of the coast pokemon",
    "vintage pokemon",
    "old pokemon cards",
    "original pokemon 1999",
    "pokemon 90s",
    "pocket monsters cards",
    "pokemon rumble",
    # ── Language / variant ────────────────────────────────────────────
    "japanese pokemon cards",
    "pokemon cards japanese",
    # ── Bulk / volume terms ───────────────────────────────────────────
    "pokemon cards lot",
    "pokemon bulk",
    "pokemon common lot",
    "pokemon mixed lot",
    "1000 pokemon cards",
    "pokemon box lot",
    "pokemon storage",
]

# Subset of high-signal terms for platforms with strict rate limits
# and for non-TX Craigslist cities (catches 90%+ of deals)
SEARCH_TERMS_SHORT: list[str] = [
    "pokemon cards",
    "pokemon card lot",
    "pokemon collection",
    "pokemon base set",
    "pokemon 1st edition",
    "vintage pokemon cards",
    "pokemon bulk lot",
    "WOTC pokemon",
    "pokemon holo",
    "pokemon ex",
    "japanese pokemon cards",
    "pokemon binder",
]

# Terms for estate / auction sites (broader to catch unlabeled lots)
SEARCH_TERMS_ESTATE: list[str] = [
    "pokemon",
    "trading cards",
    "collectible cards",
    "card collection",
    "games toys cards",
    "pocket monsters",
]
