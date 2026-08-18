"""Shop inventory deal scorer.

Analyzes individual cards/products from card shop websites to find
items priced below market value with high grading/resale potential.

Uses Claude to estimate market value, grading potential, and profit margin.
"""

from __future__ import annotations

import json
import logging
import re

import anthropic

logger = logging.getLogger(__name__)

MODEL = "claude-sonnet-4-20250514"
MAX_DESCRIPTION_CHARS = 1_500

_SYSTEM = """\
You are an expert Pokémon TCG market analyst and professional card grader \
with 20+ years of experience. You know current market prices for every set \
from Base Set (1999) through modern releases. You specialize in identifying \
cards that are underpriced relative to market value and cards with high \
grading ROI (return on investment when sent to PSA/CGC/BGS).

KEY KNOWLEDGE:
- Cards most profitable to grade (raw → PSA 10 multiplier):
  * 1st Edition Base Set holos: 10-50x (Charizard raw ~$500→PSA 10 $25,000+)
  * Shadowless Base Set holos: 5-20x
  * Crystal cards (Aquapolis/Skyridge): 5-15x
  * Gold Star cards: 5-15x
  * Shining cards (Neo Revelation/Destiny): 5-10x
  * E-reader holos (Expedition/Aquapolis/Skyridge): 3-8x
  * Ex-era full art/holos: 3-6x
  * Japanese exclusive promos: 3-8x
  * Modern Alt Art / Illustration Rare: 2-5x
  * Modern Hyper/Rainbow Rare: 1.5-3x

- PSA grading costs ~$20-150 per card depending on tier
- BGS/CGC similar pricing
- Not all cards are worth grading — only grade if PSA 9+ value > raw price + grading fee

- Market price references (raw, NM condition):
  * Base Set Charizard (unlimited holo): $150-250
  * Base Set Charizard (1st Edition): $3,000-8,000
  * Base Set Blastoise (unlimited holo): $40-80
  * Base Set Venusaur (unlimited holo): $30-60
  * Jungle/Fossil holos: $10-50
  * Team Rocket holos: $15-60 (Dark Charizard $60-100)
  * Gym Heroes/Challenge holos: $15-80
  * Neo Genesis holos (Lugia $150-300): $10-300
  * Neo Discovery/Revelation/Destiny holos: $15-100
  * Legendary Collection reverse holos: $20-200+
  * Expedition/Aquapolis/Skyridge holos: $30-500+
  * Crystal cards: $200-2000+
  * Gold Stars: $100-3000+
  * Shining cards: $50-500+
  * Ex-era holos/ex cards: $5-100
  * Modern sealed booster box: varies by set ($90-300+)
  * Modern ETB: $35-60 retail
  * Modern single packs: $4-5 retail

Respond with ONLY valid JSON — no markdown fences, no preamble."""

_USER_TEMPLATE = """\
Analyze this card shop product listing. Determine if it's a good deal \
compared to current market prices, and assess its grading/resale potential.

PRODUCT
-------
Shop     : {shop_name}
Product  : {title}
Price    : {price}
Details  : {description}

Evaluate and return this JSON:
{{
  "is_pokemon_cards": <true if this is a Pokemon TCG product, false otherwise>,
  "product_type": "<single_card | sealed_product | lot | accessory | other>",
  "product_name": "<clean product name>",
  "set_name": "<set name if identifiable, else 'Unknown'>",
  "era": "<WOTC | Ex-era | Diamond_Pearl | Modern | Unknown>",
  "estimated_market_value": <float, estimated current market value in dollars for this item in NM/raw condition>,
  "shop_price": <float, the shop's asking price>,
  "percent_of_market": <int, shop price as % of market value. 100 = full price, 80 = 20% below market>,
  "is_good_deal": <true if percent_of_market <= 90 (10%+ below market)>,
  "grading_potential": {{
    "worth_grading": <true/false>,
    "estimated_psa10_value": <float or null, what a PSA 10 would sell for>,
    "grading_cost": <float, estimated grading fee>,
    "grading_roi": <float or null, (psa10_value - shop_price - grading_cost) / (shop_price + grading_cost) * 100, as a percentage>,
    "grade_difficulty": "<easy | moderate | hard, how hard is PSA 10 for this card/product>"
  }},
  "profit_potential": {{
    "buy_and_flip_profit": <float, market_value - shop_price>,
    "grade_and_sell_profit": <float or null, psa10_value - shop_price - grading_cost>,
    "best_strategy": "<buy_and_flip | grade_and_sell | hold | pass>"
  }},
  "reason": "<2-3 sentences explaining why this is or isn't a good deal>",
  "deal_score": <int 0-100, overall deal quality. 90+ = incredible deal, 80+ = great deal, 70+ = good deal, 60+ = fair, below 60 = pass>
}}"""


def _strip_fences(text: str) -> str:
    text = re.sub(r"^```(?:json)?\s*\n?", "", text.strip())
    text = re.sub(r"\n?```$", "", text)
    return text.strip()


def score_shop_product(product: dict) -> dict | None:
    """Score a single shop product for deal potential.

    Returns a deal analysis dict or None on failure.
    """
    client = anthropic.Anthropic()

    description = product.get("description") or ""
    if len(description) > MAX_DESCRIPTION_CHARS:
        description = description[:MAX_DESCRIPTION_CHARS] + "..."

    prompt = _USER_TEMPLATE.format(
        shop_name=product.get("location") or product.get("shop_name", "Unknown"),
        title=product.get("title", "Unknown Product"),
        price=product.get("price") or "Not listed",
        description=description,
    )

    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=1024,
            system=_SYSTEM,
            messages=[{"role": "user", "content": prompt}],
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
        logger.error("JSON parse failed (%s): %.200s", e, raw)
        return None

    return data
