"""Facebook Marketplace scraper — Playwright browser automation.

Searches within 150 miles of San Antonio TX 78201.
Requires a one-time manual login to save browser cookies.

First-time setup:
    python -c "from scraper.facebook import login_once; login_once()"

This opens a visible browser window. Log into Facebook, then close it.
Your session cookies are saved so future scrapes run headless.
"""

from __future__ import annotations

import logging
import random
import re
import time
from urllib.parse import quote_plus

from .browser import (
    FB_STATE_DIR,
    human_delay,
    launch_browser,
    medium_delay,
    scroll_page,
    short_delay,
)
from .search_terms import SEARCH_TERMS_SHORT

logger = logging.getLogger(__name__)

PLATFORM = "facebook"

# San Antonio, TX — Facebook Marketplace location params
# lat/lng used in the URL for local results
SA_LAT = 29.4241
SA_LNG = -98.4936
RADIUS_MILES = 150
# Facebook uses km internally: 150mi ~ 241km — round to 241
RADIUS_KM = 241

MAX_RESULTS_PER_TERM = 30


def login_once() -> None:
    """Open a visible browser for one-time Facebook login.

    After you log in, close the browser — cookies are saved
    so future scrapes run headless without re-login.
    """
    with launch_browser(headless=False, state_dir=FB_STATE_DIR) as (browser, ctx, page):
        page.goto("https://www.facebook.com/login", wait_until="networkidle")
        print("\n" + "=" * 60)
        print("LOG INTO FACEBOOK in the browser window.")
        print("Once you see your feed, close this terminal prompt.")
        print("Your login will be saved for future headless scrapes.")
        print("=" * 60 + "\n")
        input("Press ENTER after you've logged in and see your feed...")
    print("Facebook login saved! Future scrapes will run headless.")


def _build_marketplace_url(term: str) -> str:
    """Build a Facebook Marketplace search URL."""
    # Facebook Marketplace search URL format
    encoded = quote_plus(term)
    return (
        f"https://www.facebook.com/marketplace/sanantonio/search?"
        f"query={encoded}"
        f"&exact=false"
        f"&sortBy=creation_time_descend"
        f"&daysSinceListed=7"
    )


def _extract_listings(page) -> list[dict]:
    """Extract listing data from the current Marketplace search page."""
    listings = []

    # Scroll to load more results
    scroll_page(page, times=4)
    short_delay()

    # Facebook Marketplace listings are in link elements pointing to /marketplace/item/
    try:
        # Get all marketplace item links
        links = page.query_selector_all('a[href*="/marketplace/item/"]')

        seen_urls: set[str] = set()
        for link in links[:MAX_RESULTS_PER_TERM]:
            try:
                href = link.get_attribute("href") or ""
                # Normalise URL — strip tracking params
                if "/marketplace/item/" in href:
                    # Extract item ID
                    match = re.search(r'/marketplace/item/(\d+)', href)
                    if match:
                        item_id = match.group(1)
                        url = f"https://www.facebook.com/marketplace/item/{item_id}/"
                    else:
                        url = href.split("?")[0]
                else:
                    continue

                if url in seen_urls:
                    continue
                seen_urls.add(url)

                # Try to extract text content from the link and its children
                text = link.inner_text().strip()
                lines = [l.strip() for l in text.split("\n") if l.strip()]

                # Facebook typically shows: price, title, location
                price = None
                title = ""
                location = ""

                for line in lines:
                    if line.startswith("$") or re.match(r'^\$[\d,]+', line):
                        price = line
                    elif not title:
                        title = line
                    elif not location:
                        location = line

                # If we got price first, title might be second
                if not title and len(lines) > 1:
                    title = lines[1] if lines[0].startswith("$") else lines[0]

                if title:
                    listings.append({
                        "url": url,
                        "platform": PLATFORM,
                        "title": title[:200],
                        "description": " | ".join(lines),
                        "price": price,
                        "location": location or "San Antonio, TX area",
                        "posted_date": "",
                    })
            except Exception as e:
                logger.debug("Error extracting FB listing: %s", e)
                continue

    except Exception as e:
        logger.warning("Error querying FB marketplace listings: %s", e)

    return listings


def scrape_all() -> list[dict]:
    """Scrape Facebook Marketplace for all search terms."""
    # Check if we have saved login state
    state_file = FB_STATE_DIR / "state.json"
    if not state_file.exists():
        logger.warning(
            "Facebook login required! Run: "
            'python -c "from scraper.facebook import login_once; login_once()"'
        )
        return []

    all_listings: list[dict] = []
    seen_urls: set[str] = set()

    try:
        with launch_browser(headless=True, state_dir=FB_STATE_DIR) as (browser, ctx, page):
            for term in SEARCH_TERMS_SHORT:
                logger.info("  Facebook Marketplace → %s", term)

                url = _build_marketplace_url(term)
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=30000)
                except Exception as e:
                    logger.warning("FB page load failed for '%s': %s", term, e)
                    medium_delay()
                    continue

                # Wait for content to render
                short_delay()

                # Check if we got logged out
                if "login" in page.url.lower():
                    logger.error(
                        "Facebook session expired! Re-run: "
                        'python -c "from scraper.facebook import login_once; login_once()"'
                    )
                    break

                results = _extract_listings(page)

                new = 0
                for item in results:
                    item_url = item.get("url", "")
                    if item_url and item_url not in seen_urls:
                        seen_urls.add(item_url)
                        all_listings.append(item)
                        new += 1

                logger.info("    %d new listings for '%s'", new, term)

                # Human-like delay between searches (15-45 seconds)
                human_delay()

    except Exception as e:
        logger.error("Facebook scraper error: %s", e)

    logger.info("Facebook Marketplace scrape complete — %d unique listings", len(all_listings))
    return all_listings
