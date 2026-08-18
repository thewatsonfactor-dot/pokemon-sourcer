"""EstateSales.net scraper — Playwright browser automation.

Searches upcoming sales within 100 miles of San Antonio TX.
Looks for descriptions mentioning: games, toys, collectibles, cards, pokemon.
"""

from __future__ import annotations

import logging
import re

from .browser import launch_browser, medium_delay, scroll_page, short_delay
from .search_terms import SEARCH_TERMS_ESTATE

logger = logging.getLogger(__name__)

PLATFORM = "estatesales"
ZIP_CODE = "78201"
RADIUS_MILES = 100
MAX_RESULTS = 50


def _build_url(term: str) -> str:
    encoded = term.replace(" ", "+")
    return (
        f"https://www.estatesales.net/search"
        f"?zip={ZIP_CODE}&radius={RADIUS_MILES}"
        f"&q={encoded}"
    )


def _extract_listings(page) -> list[dict]:
    """Extract estate sale listings from search results."""
    listings = []

    scroll_page(page, times=3)
    short_delay()

    try:
        # EstateSales.net uses various card layouts
        cards = page.query_selector_all(
            ".sale-card, .sale-listing, .result-item, "
            "article, [class*='sale-result']"
        )

        seen: set[str] = set()
        for card in cards[:MAX_RESULTS]:
            try:
                link = card.query_selector(
                    "a[href*='/sale/'], a[href*='/TX/'], a[href*='/estate-sale/']"
                )
                if not link:
                    continue

                href = link.get_attribute("href") or ""
                if href.startswith("/"):
                    href = f"https://www.estatesales.net{href}"
                url = href.split("?")[0]

                if url in seen:
                    continue
                seen.add(url)

                # Get all text content
                text = card.inner_text().strip()
                lines = [l.strip() for l in text.split("\n") if l.strip()]

                title = lines[0] if lines else ""
                description = " | ".join(lines[1:4]) if len(lines) > 1 else ""

                # Try to find date info
                dates = ""
                for line in lines:
                    if re.search(r'\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b', line, re.I):
                        dates = line
                        break

                # Try to find location
                location = ""
                for line in lines:
                    if re.search(r'\b(TX|Texas)\b', line, re.I):
                        location = line
                        break

                listings.append({
                    "url": url,
                    "platform": PLATFORM,
                    "title": title[:200],
                    "description": f"{description} | Dates: {dates}".strip(" |"),
                    "price": None,
                    "location": location or "San Antonio TX area",
                    "posted_date": dates,
                })
            except Exception:
                continue
    except Exception as e:
        logger.warning("Error extracting EstateSales listings: %s", e)

    return listings


def scrape_all() -> list[dict]:
    """Scrape EstateSales.net with Playwright."""
    all_listings: list[dict] = []
    seen_urls: set[str] = set()

    try:
        with launch_browser() as (browser, ctx, page):
            for term in SEARCH_TERMS_ESTATE:
                logger.info("  EstateSales.net → %s", term)

                try:
                    page.goto(_build_url(term),
                              wait_until="domcontentloaded", timeout=30000)
                except Exception as e:
                    logger.warning("EstateSales page load failed for '%s': %s", term, e)
                    medium_delay()
                    continue

                short_delay()
                results = _extract_listings(page)

                new = 0
                for item in results:
                    url = item.get("url", "")
                    if url and url not in seen_urls:
                        seen_urls.add(url)
                        all_listings.append(item)
                        new += 1

                if new:
                    logger.info("    %d new listings for '%s'", new, term)
                medium_delay()

    except Exception as e:
        logger.error("EstateSales scraper error: %s", e)

    logger.info("EstateSales scrape complete — %d unique listings", len(all_listings))
    return all_listings
