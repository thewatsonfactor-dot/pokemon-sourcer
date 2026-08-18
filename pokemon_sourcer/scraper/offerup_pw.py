"""OfferUp scraper — Playwright browser automation.

Searches within 150 miles of San Antonio TX. Sort by newest.
Uses a real browser to bypass bot detection that blocks HTTP requests.
"""

from __future__ import annotations

import logging
import re
from urllib.parse import quote_plus

from .browser import launch_browser, medium_delay, scroll_page, short_delay
from .search_terms import SEARCH_TERMS_SHORT

logger = logging.getLogger(__name__)

PLATFORM = "offerup"

# San Antonio, TX
SA_LAT = 29.4241
SA_LNG = -98.4936
RADIUS_MILES = 150

MAX_RESULTS_PER_TERM = 30


def _build_url(term: str) -> str:
    encoded = quote_plus(term)
    return (
        f"https://offerup.com/search/?q={encoded}"
        f"&delivery_param=all&sort=-posted"
    )


def _extract_listings(page) -> list[dict]:
    """Extract listing data from OfferUp search results page."""
    listings = []

    scroll_page(page, times=3)
    short_delay()

    # OfferUp listings are typically in card-like elements with links to /item/
    try:
        links = page.query_selector_all('a[href*="/item/"]')

        seen: set[str] = set()
        for link in links[:MAX_RESULTS_PER_TERM]:
            try:
                href = link.get_attribute("href") or ""
                if not href:
                    continue

                # Normalise
                if href.startswith("/"):
                    href = f"https://offerup.com{href}"
                url = href.split("?")[0]

                if url in seen:
                    continue
                seen.add(url)

                text = link.inner_text().strip()
                lines = [l.strip() for l in text.split("\n") if l.strip()]

                price = None
                title = ""
                location = ""

                for line in lines:
                    if re.match(r'^\$[\d,\.]+', line):
                        price = line
                    elif not title and len(line) > 3:
                        title = line
                    elif not location and len(line) > 2:
                        location = line

                if title:
                    listings.append({
                        "url": url,
                        "platform": PLATFORM,
                        "title": title[:200],
                        "description": " | ".join(lines),
                        "price": price,
                        "location": location or "San Antonio area",
                        "posted_date": "",
                    })
            except Exception:
                continue
    except Exception as e:
        logger.warning("Error extracting OfferUp listings: %s", e)

    return listings


def scrape_all() -> list[dict]:
    """Scrape OfferUp with Playwright. Returns deduplicated listings."""
    all_listings: list[dict] = []
    seen_urls: set[str] = set()

    try:
        with launch_browser() as (browser, ctx, page):
            # Set location via geolocation
            ctx.grant_permissions(["geolocation"])
            ctx.set_geolocation({"latitude": SA_LAT, "longitude": SA_LNG})

            for term in SEARCH_TERMS_SHORT:
                logger.info("  OfferUp → %s", term)

                try:
                    page.goto(_build_url(term),
                              wait_until="domcontentloaded", timeout=30000)
                except Exception as e:
                    logger.warning("OfferUp page load failed for '%s': %s", term, e)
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
        logger.error("OfferUp scraper error: %s", e)

    logger.info("OfferUp scrape complete — %d unique listings", len(all_listings))
    return all_listings
