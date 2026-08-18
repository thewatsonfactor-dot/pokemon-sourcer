"""eBay scraper — Playwright browser automation.

Scrapes both Buy It Now AND auction listings for Pokemon cards.
Category 2536 = Pokemon Individual Cards.
Sort by newly listed.
Flags auctions ending within 2 hours as URGENT.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from .browser import launch_browser, medium_delay, scroll_page, short_delay
from .search_terms import SEARCH_TERMS_SHORT

logger = logging.getLogger(__name__)

PLATFORM = "ebay"
MAX_RESULTS_PER_TERM = 40

# Urgency threshold — auctions ending within this many hours
URGENT_HOURS = 2


def _build_url(term: str, listing_type: str = "all") -> str:
    """Build eBay search URL.

    listing_type: 'all' (BIN + auction), 'auction', 'bin'
    """
    params = {
        "_nkw": term,
        "_sop": "10",   # Sort: Newly listed
        "_ipg": "60",   # Results per page
        "rt": "nc",
    }

    if listing_type == "auction":
        params["LH_Auction"] = "1"
    elif listing_type == "bin":
        params["LH_BIN"] = "1"

    return f"https://www.ebay.com/sch/i.html?{urlencode(params)}"


def _parse_time_left(time_text: str) -> timedelta | None:
    """Parse eBay time-left strings like '1h 23m' or '2d 5h' into timedelta."""
    if not time_text:
        return None

    hours = 0
    minutes = 0
    days = 0

    d_match = re.search(r'(\d+)\s*d', time_text, re.IGNORECASE)
    h_match = re.search(r'(\d+)\s*h', time_text, re.IGNORECASE)
    m_match = re.search(r'(\d+)\s*m', time_text, re.IGNORECASE)

    if d_match:
        days = int(d_match.group(1))
    if h_match:
        hours = int(h_match.group(1))
    if m_match:
        minutes = int(m_match.group(1))

    if days == 0 and hours == 0 and minutes == 0:
        return None

    return timedelta(days=days, hours=hours, minutes=minutes)


def _extract_listings(page) -> list[dict]:
    """Extract listing data from eBay search results."""
    listings = []

    scroll_page(page, times=3)
    short_delay()

    try:
        items = page.query_selector_all(".s-item")

        seen: set[str] = set()
        for item in items[:MAX_RESULTS_PER_TERM]:
            try:
                link = item.query_selector(".s-item__link")
                if not link:
                    continue

                href = link.get_attribute("href") or ""
                if "ebay.com/itm/" not in href:
                    continue
                url = href.split("?")[0]

                if url in seen:
                    continue
                seen.add(url)

                # Title
                title_el = item.query_selector(".s-item__title")
                title = title_el.inner_text().strip() if title_el else ""
                if title.lower().startswith("shop on ebay"):
                    continue

                # Price
                price_el = item.query_selector(".s-item__price")
                price = price_el.inner_text().strip() if price_el else None

                # Auction vs BIN
                bid_el = item.query_selector(
                    ".s-item__bidCount, .s-item__bids"
                )
                is_auction = bid_el is not None
                listing_type = "auction" if is_auction else "buy_it_now"

                # Time left (auctions)
                time_el = item.query_selector(
                    ".s-item__time-end, .s-item__time-left"
                )
                time_text = time_el.inner_text().strip() if time_el else ""

                # Check urgency — auction ending within 2 hours
                is_urgent = False
                if is_auction and time_text:
                    remaining = _parse_time_left(time_text)
                    if remaining and remaining <= timedelta(hours=URGENT_HOURS):
                        is_urgent = True
                        logger.info(
                            "  URGENT AUCTION: %s — ending in %s",
                            title[:50], time_text
                        )

                # Location
                loc_el = item.query_selector(
                    ".s-item__itemLocation, .s-item__location"
                )
                location = loc_el.inner_text().strip() if loc_el else ""

                # Build description with auction info
                desc_parts = [f"[{listing_type.upper()}]"]
                if time_text:
                    desc_parts.append(f"Time left: {time_text}")
                if is_urgent:
                    desc_parts.append("*** URGENT — ENDING SOON ***")
                if bid_el:
                    desc_parts.append(f"Bids: {bid_el.inner_text().strip()}")

                listings.append({
                    "url": url,
                    "platform": PLATFORM,
                    "title": f"{'[URGENT] ' if is_urgent else ''}{title}",
                    "description": " | ".join(desc_parts),
                    "price": price,
                    "location": location,
                    "posted_date": "",
                    "is_urgent": is_urgent,
                    "listing_type": listing_type,
                })
            except Exception:
                continue
    except Exception as e:
        logger.warning("Error extracting eBay listings: %s", e)

    return listings


def scrape_all() -> list[dict]:
    """Scrape eBay with Playwright. Returns deduplicated listings.

    Searches both Buy It Now and Auction listings.
    """
    all_listings: list[dict] = []
    seen_urls: set[str] = set()

    try:
        with launch_browser() as (browser, ctx, page):
            for term in SEARCH_TERMS_SHORT:
                logger.info("  eBay → %s", term)

                # Search all listing types (BIN + Auction combined)
                try:
                    page.goto(_build_url(term, "all"),
                              wait_until="domcontentloaded", timeout=30000)
                except Exception as e:
                    logger.warning("eBay page load failed for '%s': %s", term, e)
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
        logger.error("eBay scraper error: %s", e)

    urgent_count = sum(1 for l in all_listings if l.get("is_urgent"))
    logger.info(
        "eBay scrape complete — %d unique listings (%d URGENT)",
        len(all_listings), urgent_count
    )
    return all_listings
