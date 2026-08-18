"""Mercari scraper — no login required.

Scrapes mercari.com search results for Pokemon cards.
Uses requests to hit Mercari's public search pages.
"""

from __future__ import annotations

import json
import logging
import random
import re
import time
from urllib.parse import quote_plus, urlencode

import requests
from bs4 import BeautifulSoup

from .search_terms import SEARCH_TERMS_SHORT

logger = logging.getLogger(__name__)

PLATFORM = "mercari"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

DELAY_MIN = 5.0
DELAY_MAX = 12.0
MAX_RESULTS_PER_TERM = 30


def _sleep() -> None:
    time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))


def _search_term(term: str, session: requests.Session) -> list[dict]:
    """Search Mercari for a single term."""
    listings = []

    params = {
        "keyword": term,
        "sortBy": "SORT_BY_CREATED_TIME",
        "itemStatuses": "ITEM_STATUS_ON_SALE",
    }
    search_url = f"https://www.mercari.com/search/?{urlencode(params)}"

    try:
        resp = session.get(search_url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
    except requests.exceptions.RequestException as e:
        logger.warning("Mercari request failed for '%s': %s", term, e)
        return []

    # Mercari embeds data in Next.js __NEXT_DATA__
    match = re.search(
        r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>',
        resp.text,
        re.DOTALL,
    )
    if match:
        try:
            page_data = json.loads(match.group(1))
            props = page_data.get("props", {}).get("pageProps", {})
            items = props.get("searchResults", []) or props.get("items", [])
            if isinstance(items, dict):
                items = items.get("data", [])
        except (json.JSONDecodeError, AttributeError):
            items = []
    else:
        # Fallback: parse HTML directly
        items = []
        soup = BeautifulSoup(resp.text, "lxml")
        for card in soup.select("[data-testid='SearchResults'] a, .SearchResults a")[:MAX_RESULTS_PER_TERM]:
            href = card.get("href", "")
            if "/item/" not in href:
                continue
            if href.startswith("/"):
                href = f"https://www.mercari.com{href}"

            title_el = card.select_one("[class*='ItemName'], [data-testid*='name']")
            price_el = card.select_one("[class*='Price'], [data-testid*='price']")

            listings.append({
                "url": href,
                "platform": PLATFORM,
                "title": title_el.get_text(strip=True) if title_el else "",
                "description": "",
                "price": price_el.get_text(strip=True) if price_el else None,
                "location": "USA",
                "posted_date": "",
            })

    # Process Next.js items if found
    for item in items[:MAX_RESULTS_PER_TERM] if not listings else []:
        try:
            item_id = item.get("id", "")
            title = item.get("name") or item.get("title", "")
            price_val = item.get("price") or ""
            price = f"${price_val}" if price_val else None
            description = item.get("description", "")
            url = f"https://www.mercari.com/us/item/{item_id}/" if item_id else ""

            if not url or not title:
                continue

            listings.append({
                "url": url,
                "platform": PLATFORM,
                "title": title,
                "description": description,
                "price": price,
                "location": "USA",
                "posted_date": item.get("created", ""),
            })
        except (KeyError, TypeError):
            continue

    return listings


def scrape_all() -> list[dict]:
    """Scrape Mercari for all search terms. Returns deduplicated listings."""
    session = requests.Session()
    all_listings: list[dict] = []
    seen_urls: set[str] = set()

    for term in SEARCH_TERMS_SHORT:
        logger.info("  Mercari → %s", term)
        _sleep()

        try:
            results = _search_term(term, session)
        except Exception as e:
            logger.error("Mercari unexpected error for '%s': %s", term, e)
            continue

        new = 0
        for item in results:
            url = item.get("url", "")
            if url and url not in seen_urls:
                seen_urls.add(url)
                all_listings.append(item)
                new += 1

        logger.info("    %d new listings for '%s'", new, term)

    logger.info("Mercari scrape complete — %d unique listings", len(all_listings))
    return all_listings
