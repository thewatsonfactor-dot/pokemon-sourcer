"""Claude API scorer.

Sends each new listing to Claude and returns a structured score object.
Only listings scoring >= PASS_THRESHOLD are forwarded for alerting.
"""

from __future__ import annotations

import json
import logging
import re

import anthropic

logger = logging.getLogger(__name__)

MODEL = "claude-sonnet-4-20250514"
PASS_THRESHOLD = 70
MAX_DESCRIPTION_CHARS = 2_000

_SYSTEM = """\
You are an expert Pokémon card collector and reseller with 20+ years of \
experience buying and selling rare cards. You specialize in:
- WOTC-era cards (1999–2003): Base Set, Jungle, Fossil, Team Rocket, \
  Gym Heroes/Challenge, Legendary Collection, Expedition, Aquapolis, Skyridge
- Mid-era Ex sets: Ruby & Sapphire, Sandstorm, Team Rocket Returns, \
  Ex Deoxys, Ex Emerald, Ex Dragon, Holon Phantoms, Crystal Guardians, \
  Ex Power Keepers, Pop Series
- Key card types: 1st Edition, Shadowless, Holo, Reverse Holo, Stamped, \
  Promo, E-reader cards, Rumble
- Japanese and foreign language cards (Japanese most valuable after English)
- Modern bulk arbitrage (bulk commons/uncommons for resale)
- Each WOTC set comes in both 1st Edition and Unlimited printings. \
  1st Edition is ALWAYS more valuable.

You evaluate listings from multiple platforms to identify undervalued deals.

Respond with ONLY valid JSON — no markdown fences, no preamble, no trailing text."""

_USER_TEMPLATE = """\
Analyze this Craigslist listing for a Pokémon card buyer/reseller and score it.

LISTING
-------
Platform : {platform}
Title    : {title}
Price    : {price}
Location : {location}
Posted   : {posted_date}

Description:
{description}

SCORING HAS TWO TRACKS — use whichever produces the HIGHER total_score.

═══════════════════════════════════════════════════════════════════════════
TRACK A: VINTAGE / WOTC (1999–2003)
═══════════════════════════════════════════════════════════════════════════
Score the listing on these 5 dimensions (0–100 each):

1. pokemon_relevance      — Is this definitely about Pokémon CARDS
   (not merch, plushies, Yu-Gi-Oh, Magic, sports cards)?
2. vintage_likelihood     — Probability of valuable vintage cards.
   Apply these BONUSES to the base score:
     * 1st Edition stamp mentioned                = +25
     * Shadowless mentioned                       = +20
     * Any WOTC set name mentioned (Base Set, Base Set 2, Jungle,
       Fossil, Team Rocket, Gym Heroes, Gym Challenge, Neo Genesis,
       Neo Discovery, Neo Revelation, Neo Destiny,
       Legendary Collection, Expedition, Aquapolis, Skyridge) = +15
     * Any Mid-Era Ex set mentioned (Ruby & Sapphire, Sandstorm,
       Team Rocket Returns, Ex Deoxys, Ex Emerald, Ex Dragon,
       Holon Phantoms, Crystal Guardians, Power Keepers,
       Pop Series)                                 = +12
     * E-reader cards mentioned                    = +15
     * Stamped / Reverse Holo mentioned            = +8
     * Promo cards mentioned                       = +5
     * Japanese or foreign language cards           = +10
     * "Pocket Monsters" mentioned                 = +10
     * Rumble cards mentioned                      = +10
     * 1999–2003 era or "old"/"original"/"90s"     = +10
3. bulk_volume_signal     — Evidence of a large collection
   (100+ cards, full binders, box lots, weight/count mentioned).
4. price_to_value_ratio   — How favorable is the asking price vs
   market value? Use 50 if no price given. Reference values:
     * 1st Edition holos  = $50–$5,000+ per card
     * Shadowless holos   = $30–$2,000+ per card
     * Unlimited WOTC holos = $10–$500 per card
     * WOTC non-holo rares = $1–$30 per card
5. seller_urgency         — Motivated-seller signals
   (moving, estate sale, divorce, "must sell", quick-sale language).

Weighted total (vintage track):
  total_score = round(
      pokemon_relevance    * 0.25 +
      vintage_likelihood   * 0.30 +
      bulk_volume_signal   * 0.15 +
      price_to_value_ratio * 0.20 +
      seller_urgency       * 0.10
  )

═══════════════════════════════════════════════════════════════════════════
TRACK B: BULK / MODERN ARBITRAGE
═══════════════════════════════════════════════════════════════════════════
If the listing is primarily modern bulk (commons, uncommons, mixed lots):

  * 100+ cards for under $0.10 / card  → base score 75
  * 500+ cards for under $0.07 / card  → base score 80
  * 1000+ cards for under $0.05 / card → base score 85
  * "some holos" or "some rares" mentioned → +10 bonus on top
  * Mixed lot with ANY vintage cards mentioned → calculate the
    vintage portion separately at Track A rates, add $0.05/card
    for the remaining modern bulk.

Bulk resale reference: modern bulk = $0.03–$0.10 per card.

═══════════════════════════════════════════════════════════════════════════
ALWAYS SKIP (score ≤ 30 regardless):
═══════════════════════════════════════════════════════════════════════════
  * Fewer than 50 cards total AND no vintage mention
  * Price per card over $0.50 AND no vintage/holo mention
  * Described as damaged only, no condition variety
  * Not Pokémon cards at all (merch, plush, video games, clothing)

═══════════════════════════════════════════════════════════════════════════
ESTIMATED VALUE LOGIC
═══════════════════════════════════════════════════════════════════════════
  * 1st Edition WOTC holos → $50–$5,000+ per card
  * Shadowless holos       → $30–$2,000+ per card
  * Unlimited WOTC holos   → $10–$500 per card
  * WOTC 1st Edition non-holo rares → $5–$100 per card
  * E-reader holos         → $20–$300+ per card
  * Mid-era Ex holos       → $10–$200+ per card
  * Stamped / Reverse Holo → $3–$50 per card
  * Japanese vintage holos → $20–$500+ per card (slightly less than English)
  * Promo cards            → $2–$100+ depending on rarity
  * Pop Series cards       → $5–$50 per card
  * Modern bulk            → $0.03–$0.10 per card resale
  * Mixed bulk w/ vintage  → vintage portion valued separately
                             + $0.05/card for the rest

═══════════════════════════════════════════════════════════════════════════

recommended_action rules:
  CONTACT NOW  → total_score >= 85
  MONITOR      → 70 <= total_score < 85
  SKIP         → total_score < 70

Choose the track (A or B) that produces the HIGHER total_score.

Return ONLY this JSON object:
{{
  "is_pokemon_cards":      <true if the listing is about actual Pokémon CARDS (TCG), false if it is plushies, video games, clothing, toys, merch, other TCGs, or anything that is NOT Pokémon trading cards>,
  "track":                 "<VINTAGE | BULK | MIXED>",
  "scores": {{
    "pokemon_relevance":    <int 0-100>,
    "vintage_likelihood":   <int 0-100>,
    "bulk_volume_signal":   <int 0-100>,
    "price_to_value_ratio": <int 0-100>,
    "seller_urgency":       <int 0-100>
  }},
  "total_score":           <int 0-100>,
  "reason":                "<2-3 sentences explaining the key factors>",
  "estimated_value_range": "<e.g. '$200–$500' or 'Unknown'>",
  "recommended_action":    "<CONTACT NOW | MONITOR | SKIP>"
}}"""

_REQUIRED_KEYS = {
    "scores",
    "total_score",
    "reason",
    "estimated_value_range",
    "recommended_action",
}


def _build_prompt(listing: dict) -> str:
    description = listing.get("description") or "No description provided."
    if len(description) > MAX_DESCRIPTION_CHARS:
        description = description[:MAX_DESCRIPTION_CHARS] + "… [truncated]"

    return _USER_TEMPLATE.format(
        platform=listing.get("platform", "craigslist"),
        title=listing.get("title") or "N/A",
        price=listing.get("price") or "Not listed",
        location=listing.get("location") or "Unknown",
        posted_date=listing.get("posted_date") or "Unknown",
        description=description,
    )


def _strip_fences(text: str) -> str:
    """Remove markdown code fences that some models include despite instructions."""
    text = re.sub(r"^```(?:json)?\s*\n?", "", text.strip())
    text = re.sub(r"\n?```$", "", text)
    return text.strip()


def score_listing(listing: dict) -> dict | None:
    """Call Claude to score a listing.

    Returns a score dict on success, or None if the API call fails or the
    response can't be parsed.
    """
    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from env

    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=1024,
            system=_SYSTEM,
            messages=[{"role": "user", "content": _build_prompt(listing)}],
        )
    except anthropic.APIStatusError as e:
        logger.error("Anthropic API error %s: %s", e.status_code, e.message)
        return None
    except anthropic.APIConnectionError as e:
        logger.error("Anthropic connection error: %s", e)
        return None

    raw = response.content[0].text if response.content else ""
    raw = _strip_fences(raw)

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        logger.error("JSON parse failed (%s) for response: %.200s", e, raw)
        return None

    if not _REQUIRED_KEYS.issubset(data.keys()):
        missing = _REQUIRED_KEYS - data.keys()
        logger.error("Scorer response missing keys %s. Raw: %.200s", missing, raw)
        return None

    # Clamp and coerce total_score to int 0-100
    try:
        data["total_score"] = max(0, min(100, int(data["total_score"])))
    except (TypeError, ValueError):
        logger.error("Invalid total_score value: %s", data.get("total_score"))
        return None

    # Enforce action label consistency with score
    score = data["total_score"]
    if score >= 85:
        data["recommended_action"] = "CONTACT NOW"
    elif score >= PASS_THRESHOLD:
        data["recommended_action"] = "MONITOR"
    else:
        data["recommended_action"] = "SKIP"

    return data
