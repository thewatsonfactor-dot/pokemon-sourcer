"""Mercari scraper — Playwright browser automation.

Searches USA-wide for Pokemon cards. Sort by newest listed.
Uses a real browser to bypass bot detection.
"""

from __future__ import annotations

import logging
import re
from urllib.parse import quote_plus, urlencode

from .browser import launch_browser, medium_delay, scroll_page, short_delay
from .search_terms import SEARCH_TERMS_SHORT

logger = logging.getLogger(__name__)

PLATFORM = "mercari"
MAX_RESULTS_PER_TERM = 30


def _build_url(term: str) -> str:
    params = {
        "keyword": term,
        "sortBy": "SORT_BY_CREATED_TIME",
        "itemStatuses": "ITEM_STATUS_ON_SALE",
    }
    return f"https://www.mercari.com/search/?{urlencode(params)}"


def _extract_listings(page) -> list[dict]:
    """Extract listing data from Mercari search results."""
    listings = []

    scroll_page(page, times=3)
    short_delay()

    try:
        # Mercari uses various selectors — try multiple approaches
        # Look for item cards that link to /us/item/ or /item/
        cards = page.query_selector_all(
            'a[href*="/item/"], [data-testid="SearchResults"] a'
        )

        seen: set[str] = set()
        for card in cards[:MAX_RESULTS_PER_TERM]:
            try:
                href = card.get_attribute("href") or ""
                if "/item/" not in href:
                    continue
                if href.startswith("/"):
                    href = f"https://www.mercari.com{href}"
                url = href.split("?")[0]

                if url in seen:
                    continue
                seen.add(url)

                text = card.inner_text().strip()
                lines = [l.strip() for l in text.split("\n") if l.strip()]

                price = None
                title = ""

                for line in lines:
                    if re.match(r'^\$[\d,\.]+', line):
                        price = line
                    elif not title and len(line) > 3:
                        title = line

                if title:
                    listings.append({
                        "url": url,
                        "platform": PLATFORM,
                        "title": title[:200],
                        "description": " | ".join(lines),
                        "price": price,
                        "location": "USA",
                        "posted_date": "",
                    })
            except Exception:
                continue
    except Exception as e:
        logger.warning("Error extracting Mercari listings: %s", e)

    return listings


def scrape_all() -> list[dict]:
    """Scrape Mercari with Playwright. Returns deduplicated listings."""
    all_listings: list[dict] = []
    seen_urls: set[str] = set()

    try:
        with launch_browser() as (browser, ctx, page):
            for term in SEARCH_TERMS_SHORT:
                logger.info("  Mercari → %s", term)

                try:
                    page.goto(_build_url(term),
                              wait_until="domcontentloaded", timeout=30000)
                except Exception as e:
                    logger.warning("Mercari page load failed for '%s': %s", term, e)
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

                logger.info("    %d new listings for '%s'", new, term)
                medium_delay()

    except Exception as e:
        logger.error("Mercari scraper error: %s", e)

    logger.info("Mercari scrape complete — %d unique listings", len(all_listings))
    return all_listings
