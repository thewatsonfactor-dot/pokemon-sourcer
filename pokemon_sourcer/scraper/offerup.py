"""OfferUp scraper — no login required.

Scrapes offerup.com search results within 150 miles of San Antonio TX.
Uses requests + BeautifulSoup with the OfferUp public search API endpoint.
"""

from __future__ import annotations

import json
import logging
import os
import random
import time
from urllib.parse import quote_plus

import requests

from .search_terms import SEARCH_TERMS_SHORT

logger = logging.getLogger(__name__)

PLATFORM = "offerup"

# San Antonio, TX coordinates
LAT = 29.4241
LNG = -98.4936
RADIUS_MILES = 150

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/html, */*",
    "Accept-Language": "en-US,en;q=0.9",
}

DELAY_MIN = 5.0
DELAY_MAX = 12.0
MAX_RESULTS_PER_TERM = 30


def _sleep() -> None:
    time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))


def _get_proxy() -> dict | None:
    proxy_url = os.environ.get("PROXY_URL")
    if proxy_url:
        return {"http": proxy_url, "https": proxy_url}
    return None


def _search_term(term: str, session: requests.Session) -> list[dict]:
    """Search OfferUp for a single term via their public search page."""
    listings = []

    # OfferUp public search URL
    search_url = (
        f"https://offerup.com/search/?q={quote_plus(term)}"
        f"&location={LAT},{LNG}&radius={RADIUS_MILES}&sort=date"
    )

    try:
        resp = session.get(
            search_url,
            headers=HEADERS,
            proxies=_get_proxy(),
            timeout=20,
        )
        resp.raise_for_status()
    except requests.exceptions.RequestException as e:
        logger.warning("OfferUp request failed for '%s': %s", term, e)
        return []

    # OfferUp embeds listing data in a __NEXT_DATA__ script tag
    text = resp.text

    # Try to extract JSON data from Next.js page props
    import re
    match = re.search(
        r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', text, re.DOTALL
    )
    if not match:
        logger.debug("No __NEXT_DATA__ found for '%s'", term)
        return []

    try:
        page_data = json.loads(match.group(1))
    except json.JSONDecodeError:
        logger.warning("Failed to parse OfferUp page data for '%s'", term)
        return []

    # Navigate the Next.js data structure to find listings
    try:
        props = page_data.get("props", {}).get("pageProps", {})
        # OfferUp nests listings in various keys depending on version
        items = (
            props.get("searchResults", [])
            or props.get("listings", [])
            or props.get("items", [])
        )
        if isinstance(items, dict):
            items = items.get("data", []) or items.get("items", [])
    except (AttributeError, TypeError):
        items = []

    for item in items[:MAX_RESULTS_PER_TERM]:
        try:
            listing_id = item.get("id") or item.get("listingId", "")
            title = item.get("title", "")
            price_val = item.get("price") or item.get("amount", "")
            price = f"${price_val}" if price_val else None
            description = item.get("description") or item.get("body", "")
            location = item.get("locationName") or item.get("city", "")
            posted = item.get("postedDate") or item.get("createdDate", "")
            url = f"https://offerup.com/item/detail/{listing_id}" if listing_id else ""

            if not url or not title:
                continue

            listings.append({
                "url": url,
                "platform": PLATFORM,
                "title": title,
                "description": description,
                "price": price,
                "location": location,
                "posted_date": posted,
            })
        except (KeyError, TypeError):
            continue

    return listings


def scrape_all() -> list[dict]:
    """Scrape OfferUp for all search terms. Returns deduplicated listings."""
    session = requests.Session()
    all_listings: list[dict] = []
    seen_urls: set[str] = set()

    for term in SEARCH_TERMS_SHORT:
        logger.info("  OfferUp → %s", term)
        _sleep()

        try:
            results = _search_term(term, session)
        except Exception as e:
            logger.error("OfferUp unexpected error for '%s': %s", term, e)
            continue

        new = 0
        for item in results:
            url = item.get("url", "")
            if url and url not in seen_urls:
                seen_urls.add(url)
                all_listings.append(item)
                new += 1

        logger.info("    %d new listings for '%s'", new, term)

    logger.info("OfferUp scrape complete — %d unique listings", len(all_listings))
    return all_listings
