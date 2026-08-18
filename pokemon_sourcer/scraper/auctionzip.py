"""AuctionZip scraper — no login required.

Scrapes upcoming auctions near San Antonio TX from auctionzip.com.
"""

from __future__ import annotations

import logging
import random
import time
from urllib.parse import urlencode

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

PLATFORM = "auctionzip"

ZIP_CODE = "78201"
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


def scrape_all() -> list[dict]:
    """Scrape AuctionZip for upcoming auctions near San Antonio."""
    session = requests.Session()
    listings = []
    seen_urls: set[str] = set()

    search_url = (
        f"https://www.auctionzip.com/search.html"
        f"?zip={ZIP_CODE}&radius={RADIUS_MILES}&kwd=pokemon+cards+toys+collectibles"
    )

    logger.info("  AuctionZip → zip %s, %d mi radius", ZIP_CODE, RADIUS_MILES)
    _sleep()

    try:
        resp = session.get(search_url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
    except requests.exceptions.RequestException as e:
        logger.warning("AuctionZip request failed: %s", e)
        return []

    soup = BeautifulSoup(resp.text, "lxml")

    for card in soup.select(
        ".auction-item, .listing, .result-row, "
        "[class*='auction'], article, .card"
    )[:MAX_RESULTS]:
        link = card.select_one("a[href*='/auction-catalog/'], a[href*='/auction/']")
        if not link:
            continue

        href = link.get("href", "")
        if href.startswith("/"):
            href = f"https://www.auctionzip.com{href}"
        if href in seen_urls:
            continue
        seen_urls.add(href)

        title_el = card.select_one("h3, h2, .title, .auction-title")
        title = title_el.get_text(strip=True) if title_el else link.get_text(strip=True)

        desc_el = card.select_one(".description, .details, p")
        description = desc_el.get_text(strip=True) if desc_el else ""

        date_el = card.select_one(".date, time, .auction-date")
        auction_date = date_el.get_text(strip=True) if date_el else ""

        location_el = card.select_one(".location, address, .city-state")
        location = location_el.get_text(strip=True) if location_el else ""

        listings.append({
            "url": href,
            "platform": PLATFORM,
            "title": title,
            "description": f"{description} | Date: {auction_date}".strip(" |"),
            "price": None,
            "location": location,
            "posted_date": auction_date,
        })

    logger.info("AuctionZip scrape complete — %d auctions found", len(listings))
    return listings
