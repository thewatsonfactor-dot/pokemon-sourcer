"""EstateSales.net scraper — no login required.

Scrapes upcoming estate sales within 100 miles of San Antonio TX
and searches for keywords that might indicate card/game collections.
"""

from __future__ import annotations

import logging
import random
import re
import time
from urllib.parse import urlencode

import requests
from bs4 import BeautifulSoup

from .search_terms import SEARCH_TERMS_ESTATE

logger = logging.getLogger(__name__)

PLATFORM = "estatesales"

# Multiple metro areas across the US for wider coverage
SEARCH_LOCATIONS = [
    ("78201", "San Antonio TX"),
    ("77001", "Houston TX"),
    ("73301", "Austin TX"),
    ("75201", "Dallas TX"),
    ("60601", "Chicago IL"),
    ("30301", "Atlanta GA"),
    ("85001", "Phoenix AZ"),
    ("80201", "Denver CO"),
    ("32801", "Orlando FL"),
    ("19101", "Philadelphia PA"),
]
RADIUS_MILES = 100

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

DELAY_MIN = 3.0
DELAY_MAX = 8.0
MAX_RESULTS = 50


def _sleep() -> None:
    time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))


def _scrape_search(term: str, session: requests.Session, zip_code: str = "78201") -> list[dict]:
    """Search EstateSales.net for a single term near a zip code."""
    listings = []

    search_url = (
        f"https://www.estatesales.net/search"
        f"?zip={zip_code}&radius={RADIUS_MILES}"
        f"&q={requests.utils.quote(term)}"
    )

    try:
        resp = session.get(search_url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
    except requests.exceptions.RequestException as e:
        logger.warning("EstateSales request failed for '%s': %s", term, e)
        return []

    soup = BeautifulSoup(resp.text, "lxml")

    # EstateSales.net uses various card/list layouts
    for card in soup.select(".sale-card, .sale-listing, .result-item, article")[:MAX_RESULTS]:
        link = card.select_one("a[href*='/sale/'], a[href*='/TX/']")
        if not link:
            continue

        href = link.get("href", "")
        if href.startswith("/"):
            href = f"https://www.estatesales.net{href}"

        title_el = card.select_one("h3, h2, .sale-title, .title")
        title = title_el.get_text(strip=True) if title_el else link.get_text(strip=True)

        desc_el = card.select_one(".sale-description, .description, p")
        description = desc_el.get_text(strip=True) if desc_el else ""

        date_el = card.select_one(".sale-dates, .dates, time")
        dates = date_el.get_text(strip=True) if date_el else ""

        location_el = card.select_one(".sale-location, .location, address")
        location = location_el.get_text(strip=True) if location_el else ""

        listings.append({
            "url": href,
            "platform": PLATFORM,
            "title": title,
            "description": f"{description} | Dates: {dates}".strip(" |"),
            "price": None,
            "location": location,
            "posted_date": dates,
        })

    return listings


def scrape_all() -> list[dict]:
    """Scrape EstateSales.net across multiple US metros. Returns deduplicated listings."""
    session = requests.Session()
    all_listings: list[dict] = []
    seen_urls: set[str] = set()

    for zip_code, city_label in SEARCH_LOCATIONS:
        logger.info("  EstateSales.net — %s (zip %s)", city_label, zip_code)
        for term in SEARCH_TERMS_ESTATE:
            logger.info("    %s → %s", city_label, term)
            _sleep()

            try:
                results = _scrape_search(term, session, zip_code=zip_code)
            except Exception as e:
                logger.error("EstateSales unexpected error for '%s' in %s: %s", term, city_label, e)
                continue

            new = 0
            for item in results:
                url = item.get("url", "")
                if url and url not in seen_urls:
                    seen_urls.add(url)
                    all_listings.append(item)
                    new += 1

            if new:
                logger.info("      %d new listings for '%s'", new, term)

    logger.info("EstateSales scrape complete — %d unique listings", len(all_listings))
    return all_listings
