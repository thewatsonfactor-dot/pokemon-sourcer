"""eBay scraper — no API key required.

Scrapes eBay search results for Pokemon cards.
Category 2536 = Pokémon Individual Cards.
Uses public eBay search pages (no API needed).
"""

from __future__ import annotations

import logging
import random
import re
import time
from urllib.parse import urlencode

import requests
from bs4 import BeautifulSoup

from .search_terms import SEARCH_TERMS_SHORT

logger = logging.getLogger(__name__)

PLATFORM = "ebay"

# eBay category 2536 = Pokémon Individual Cards
# category 183454 = Pokémon Sealed Products
EBAY_CATEGORIES = ["2536", "183454"]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

DELAY_MIN = 4.0
DELAY_MAX = 10.0
MAX_RESULTS_PER_TERM = 30


def _sleep() -> None:
    time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))


def _search_term(term: str, session: requests.Session) -> list[dict]:
    """Search eBay for a single term — Buy It Now + Auction, newest first."""
    listings = []

    params = {
        "_nkw": term,
        "_sop": "10",        # Sort: Newly listed
        "_ipg": "60",        # Results per page
        "LH_BIN": "1",       # Buy It Now (also shows auctions in mixed view)
        "rt": "nc",
    }
    search_url = f"https://www.ebay.com/sch/i.html?{urlencode(params)}"

    try:
        resp = session.get(search_url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
    except requests.exceptions.RequestException as e:
        logger.warning("eBay request failed for '%s': %s", term, e)
        return []

    soup = BeautifulSoup(resp.text, "lxml")

    # eBay search results — s-item class
    for item in soup.select(".s-item")[:MAX_RESULTS_PER_TERM]:
        link = item.select_one(".s-item__link")
        if not link:
            continue

        href = link.get("href", "")
        # Skip eBay internal / sponsored links
        if not href or "ebay.com/itm/" not in href:
            continue
        # Clean tracking params
        href = href.split("?")[0]

        title_el = item.select_one(".s-item__title")
        title = title_el.get_text(strip=True) if title_el else ""
        # Skip the "Shop on eBay" placeholder
        if title.lower().startswith("shop on ebay"):
            continue

        price_el = item.select_one(".s-item__price")
        price = price_el.get_text(strip=True) if price_el else None

        # Check for auction vs buy-it-now
        bid_el = item.select_one(".s-item__bidCount, .s-item__bids")
        listing_type = "auction" if bid_el else "buy_it_now"

        # End time for auctions
        time_el = item.select_one(".s-item__time-end, .s-item__time-left")
        end_time = time_el.get_text(strip=True) if time_el else ""

        location_el = item.select_one(".s-item__itemLocation, .s-item__location")
        location = location_el.get_text(strip=True) if location_el else ""

        listings.append({
            "url": href,
            "platform": PLATFORM,
            "title": title,
            "description": f"[{listing_type}] {end_time}".strip(),
            "price": price,
            "location": location,
            "posted_date": "",
        })

    return listings


def scrape_all() -> list[dict]:
    """Scrape eBay for all search terms. Returns deduplicated listings."""
    session = requests.Session()
    all_listings: list[dict] = []
    seen_urls: set[str] = set()

    for term in SEARCH_TERMS_SHORT:
        logger.info("  eBay → %s", term)
        _sleep()

        try:
            results = _search_term(term, session)
        except Exception as e:
            logger.error("eBay unexpected error for '%s': %s", term, e)
            continue

        new = 0
        for item in results:
            url = item.get("url", "")
            if url and url not in seen_urls:
                seen_urls.add(url)
                all_listings.append(item)
                new += 1

        logger.info("    %d new listings for '%s'", new, term)

    logger.info("eBay scrape complete — %d unique listings", len(all_listings))
    return all_listings
