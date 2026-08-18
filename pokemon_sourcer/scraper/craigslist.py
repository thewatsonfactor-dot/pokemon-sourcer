"""Craigslist scraper for Pokémon card listings across Texas cities.

Covers: Austin, San Antonio, Houston, Dallas
Category: for-sale > collectibles (/search/cla)

Handles both the new cl-static-search-result HTML format and the legacy
result-row format so the scraper degrades gracefully as Craigslist updates
its front-end.
"""

from __future__ import annotations

import logging
import random
import time
from urllib.parse import urlencode

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

# ── Configuration ──────────────────────────────────────────────────────────────

# Texas cities get the full 34 search terms; other cities get 8 high-signal terms
TX_CITIES: dict[str, str] = {
    "Austin": "https://austin.craigslist.org",
    "San Antonio": "https://sanantonio.craigslist.org",
    "Houston": "https://houston.craigslist.org",
    "Dallas": "https://dallas.craigslist.org",
}

# Nationwide cities — bigger pool of sellers, more hidden gems
US_CITIES: dict[str, str] = {
    # Midwest — lots of old collections sitting in attics
    "Chicago": "https://chicago.craigslist.org",
    "Indianapolis": "https://indianapolis.craigslist.org",
    "Columbus OH": "https://columbus.craigslist.org",
    "Detroit": "https://detroit.craigslist.org",
    "Minneapolis": "https://minneapolis.craigslist.org",
    # South — estate sales, lower prices
    "Atlanta": "https://atlanta.craigslist.org",
    "Nashville": "https://nashville.craigslist.org",
    "Charlotte": "https://charlotte.craigslist.org",
    "Tampa": "https://tampa.craigslist.org",
    "Orlando": "https://orlando.craigslist.org",
    # Northeast — dense population, more sellers
    "Philadelphia": "https://philadelphia.craigslist.org",
    "Pittsburgh": "https://pittsburgh.craigslist.org",
    "Boston": "https://boston.craigslist.org",
    # West — good deals in smaller markets
    "Phoenix": "https://phoenix.craigslist.org",
    "Denver": "https://denver.craigslist.org",
    "Portland": "https://portland.craigslist.org",
    "Sacramento": "https://sacramento.craigslist.org",
    "Las Vegas": "https://lasvegas.craigslist.org",
}

CITIES: dict[str, str] = {**TX_CITIES, **US_CITIES}

# Import search terms from shared module
from .search_terms import SEARCH_TERMS, SEARCH_TERMS_SHORT

HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "DNT": "1",
}

# Polite delay range between HTTP requests (seconds)
DELAY_MIN = 2.5
DELAY_MAX = 6.0

# Cap results per search term to avoid hammering Craigslist
MAX_RESULTS_PER_TERM = 30


# ── HTTP helpers ───────────────────────────────────────────────────────────────


def _sleep() -> None:
    time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))


def _fetch(url: str, session: requests.Session) -> BeautifulSoup | None:
    try:
        resp = session.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        return BeautifulSoup(resp.text, "lxml")
    except requests.exceptions.HTTPError as e:
        logger.warning("HTTP %s for %s", e.response.status_code, url)
    except requests.exceptions.RequestException as e:
        logger.warning("Request failed for %s: %s", url, e)
    return None


# ── Search-result parsing ──────────────────────────────────────────────────────


def _parse_results_new(soup: BeautifulSoup, base_url: str) -> list[dict]:
    """Parse the newer cl-static-search-result format."""
    listings = []
    for item in soup.select("li.cl-static-search-result")[:MAX_RESULTS_PER_TERM]:
        link = item.select_one("a[href]")
        if not link:
            continue

        href = link.get("href", "")
        if href.startswith("/"):
            href = base_url + href

        title_el = item.select_one(".title")
        title = (title_el or link).get_text(strip=True)

        price_el = item.select_one(".price")
        price = price_el.get_text(strip=True) if price_el else None

        hood_el = item.select_one(".hood, .location")
        location = hood_el.get_text(strip=True).strip("() ") if hood_el else None

        listings.append(
            {"url": href, "title": title, "price": price, "location": location}
        )
    return listings


def _parse_results_legacy(soup: BeautifulSoup, base_url: str) -> list[dict]:
    """Parse the legacy result-row format."""
    listings = []
    for row in soup.select("li.result-row")[:MAX_RESULTS_PER_TERM]:
        link = row.select_one("a.result-title")
        if not link:
            continue

        href = link.get("href", "")
        if href.startswith("/"):
            href = base_url + href

        title = link.get_text(strip=True)

        price_el = row.select_one(".result-price")
        price = price_el.get_text(strip=True) if price_el else None

        hood_el = row.select_one(".result-hood")
        location = hood_el.get_text(strip=True).strip("() ") if hood_el else None

        date_el = row.select_one("time.result-date")
        posted_date = date_el.get("datetime") if date_el else None

        listings.append(
            {
                "url": href,
                "title": title,
                "price": price,
                "location": location,
                "posted_date": posted_date,
            }
        )
    return listings


def _parse_search_page(soup: BeautifulSoup, base_url: str) -> list[dict]:
    new = _parse_results_new(soup, base_url)
    return new if new else _parse_results_legacy(soup, base_url)


# ── Listing detail page ────────────────────────────────────────────────────────


def _parse_detail(soup: BeautifulSoup) -> dict:
    detail: dict = {}

    # Description – strip the QR-code/print section
    body = soup.find("section", id="postingbody")
    if body:
        for noise in body.select(".print-information, .print-qrcode-label"):
            noise.decompose()
        detail["description"] = body.get_text(separator=" ", strip=True)

    # Price
    price_el = soup.select_one("span.price")
    if price_el:
        detail["price"] = price_el.get_text(strip=True)

    # Posted date
    for sel in ("time.date.timeago", "time[datetime]"):
        time_el = soup.select_one(sel)
        if time_el:
            detail["posted_date"] = time_el.get("datetime") or time_el.get_text(strip=True)
            break

    return detail


def enrich_listing(listing: dict, session: requests.Session) -> dict:
    """Fetch the detail page and merge description + any missing fields."""
    _sleep()
    soup = _fetch(listing["url"], session)
    if not soup:
        return listing
    detail = _parse_detail(soup)
    return {**listing, **detail}


# ── City / full-pipeline scraping ──────────────────────────────────────────────


def _scrape_city(
    city_name: str, base_url: str, session: requests.Session
) -> list[dict]:
    city_listings: list[dict] = []
    seen: set[str] = set()

    # TX cities get full 34 terms, others get 8 high-signal terms
    terms = SEARCH_TERMS if base_url in TX_CITIES.values() else SEARCH_TERMS_SHORT

    for term in terms:
        params = urlencode({"query": term, "sort": "date"})
        search_url = f"{base_url}/search/cla?{params}"

        logger.info("  Searching [%s] → %s", city_name, term)
        _sleep()
        soup = _fetch(search_url, session)
        if not soup:
            continue

        results = _parse_search_page(soup, base_url)
        new = 0
        for item in results:
            url = item.get("url", "")
            if url and url not in seen:
                seen.add(url)
                item["city"] = city_name
                item["platform"] = "craigslist"
                if not item.get("location"):
                    item["location"] = city_name
                city_listings.append(item)
                new += 1

        logger.info("    %d new listings for '%s'", new, term)

    return city_listings


def scrape_all() -> list[dict]:
    """Scrape all configured cities. Returns deduplicated raw listings
    (no description yet — call enrich_listing() for each new one)."""
    session = requests.Session()
    all_listings: list[dict] = []
    seen_urls: set[str] = set()

    for city_name, base_url in CITIES.items():
        logger.info("Scraping city: %s", city_name)
        try:
            city_listings = _scrape_city(city_name, base_url, session)
        except Exception as e:
            logger.error("Unexpected error scraping %s: %s", city_name, e)
            continue

        for listing in city_listings:
            url = listing.get("url", "")
            if url and url not in seen_urls:
                seen_urls.add(url)
                all_listings.append(listing)

    logger.info("Scrape complete — %d unique listings found", len(all_listings))
    return all_listings
