"""Card shop closing / going-out-of-business monitor.

Scrapes Google, Reddit, and Craigslist for signals that local card shops
or game stores are closing and liquidating inventory. These are prime
opportunities to buy bulk Pokemon cards at deep discounts.
"""

from __future__ import annotations

import logging
import random
import re
import time
from urllib.parse import quote_plus, urlencode

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

PLATFORM = "shop_closing"

# Cities to monitor
CITIES = ["San Antonio", "Austin", "Houston", "Dallas"]
STATE = "Texas"

# Search queries targeting shop closings
CLOSING_QUERIES = [
    "card shop closing {city}",
    "card store going out of business {city}",
    "game store closing sale {city}",
    "hobby shop liquidation {city}",
    "card shop everything must go {city}",
    "TCG store closing {city} TX",
    "pokemon card store closing sale",
    "local card shop closing liquidation Texas",
]

# Craigslist queries for closing sales
CL_CLOSING_TERMS = [
    "card shop closing",
    "game store closing",
    "hobby store liquidation",
    "store closing cards",
    "everything must go cards pokemon",
    "going out of business collectibles",
]

CL_CITIES = {
    "San Antonio": "https://sanantonio.craigslist.org",
    "Austin": "https://austin.craigslist.org",
    "Houston": "https://houston.craigslist.org",
    "Dallas": "https://dallas.craigslist.org",
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

DELAY_MIN = 4.0
DELAY_MAX = 10.0


def _sleep() -> None:
    time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))


def _search_craigslist_closings(session: requests.Session) -> list[dict]:
    """Search Craigslist for card shop closing/liquidation posts."""
    listings = []
    seen: set[str] = set()

    for city_name, base_url in CL_CITIES.items():
        for term in CL_CLOSING_TERMS:
            _sleep()
            params = urlencode({"query": term, "sort": "date"})
            # Search across all for-sale categories
            search_url = f"{base_url}/search/sss?{params}"

            try:
                resp = session.get(search_url, headers=HEADERS, timeout=20)
                resp.raise_for_status()
            except requests.exceptions.RequestException:
                continue

            soup = BeautifulSoup(resp.text, "lxml")

            for item in soup.select("li.cl-static-search-result, li.result-row")[:10]:
                link = item.select_one("a[href]")
                if not link:
                    continue

                href = link.get("href", "")
                if href.startswith("/"):
                    href = base_url + href
                if href in seen:
                    continue
                seen.add(href)

                title_el = item.select_one(".title, a.result-title")
                title = (title_el or link).get_text(strip=True)

                price_el = item.select_one(".price, .result-price")
                price = price_el.get_text(strip=True) if price_el else None

                listings.append({
                    "url": href,
                    "platform": PLATFORM,
                    "title": f"[SHOP CLOSING?] {title}",
                    "description": f"Potential shop closing/liquidation in {city_name}",
                    "price": price,
                    "location": city_name,
                    "posted_date": "",
                })

    return listings


def _search_reddit_closings(session: requests.Session) -> list[dict]:
    """Search Reddit for card shop closing announcements in Texas."""
    listings = []
    seen: set[str] = set()

    queries = [
        "card shop closing Texas",
        "game store closing sale Texas",
        "LCS closing pokemon",
    ]

    for query in queries:
        _sleep()
        # Reddit public search (no API needed)
        search_url = (
            f"https://old.reddit.com/search.json"
            f"?q={quote_plus(query)}&sort=new&limit=15&t=month"
        )

        try:
            resp = session.get(
                search_url,
                headers={**HEADERS, "Accept": "application/json"},
                timeout=20,
            )
            resp.raise_for_status()
            data = resp.json()
        except (requests.exceptions.RequestException, ValueError):
            continue

        children = data.get("data", {}).get("children", [])
        for child in children:
            post = child.get("data", {})
            url = post.get("url", "")
            permalink = post.get("permalink", "")
            full_url = f"https://reddit.com{permalink}" if permalink else url

            if not full_url or full_url in seen:
                continue
            seen.add(full_url)

            title = post.get("title", "")
            selftext = (post.get("selftext") or "")[:500]
            subreddit = post.get("subreddit", "")

            listings.append({
                "url": full_url,
                "platform": PLATFORM,
                "title": f"[REDDIT r/{subreddit}] {title}",
                "description": selftext,
                "price": None,
                "location": "Texas (from Reddit)",
                "posted_date": "",
            })

    return listings


def scrape_all() -> list[dict]:
    """Search for card shop closings across multiple sources."""
    session = requests.Session()
    all_listings: list[dict] = []
    seen_urls: set[str] = set()

    logger.info("  Searching for card shop closings / liquidations...")

    # Craigslist closing searches
    try:
        cl_results = _search_craigslist_closings(session)
        for item in cl_results:
            url = item.get("url", "")
            if url and url not in seen_urls:
                seen_urls.add(url)
                all_listings.append(item)
        logger.info("    Craigslist closings: %d results", len(cl_results))
    except Exception as e:
        logger.error("    Craigslist closing search failed: %s", e)

    # Reddit closing searches
    try:
        reddit_results = _search_reddit_closings(session)
        for item in reddit_results:
            url = item.get("url", "")
            if url and url not in seen_urls:
                seen_urls.add(url)
                all_listings.append(item)
        logger.info("    Reddit closings: %d results", len(reddit_results))
    except Exception as e:
        logger.error("    Reddit closing search failed: %s", e)

    logger.info("Shop closings scrape complete — %d total results", len(all_listings))
    return all_listings
