"""StorageTreasures.com scraper — Playwright browser automation.

Upcoming auctions within 200 miles of San Antonio TX 78201.
Pulls auction title, location, date, photos, manifest description.
"""

from __future__ import annotations

import logging
import re

from .browser import launch_browser, medium_delay, scroll_page, short_delay

logger = logging.getLogger(__name__)

PLATFORM = "storage_treasures"
ZIP_CODE = "78201"
RADIUS_MILES = 200
MAX_RESULTS = 50


def _extract_listings(page) -> list[dict]:
    """Extract auction listings from StorageTreasures search results."""
    listings = []

    scroll_page(page, times=3)
    short_delay()

    try:
        cards = page.query_selector_all(
            ".auction-card, .auction-listing, .result-item, "
            "[class*='auction'], article, .card"
        )

        seen: set[str] = set()
        for card in cards[:MAX_RESULTS]:
            try:
                link = card.query_selector(
                    "a[href*='/auction'], a[href*='/unit'], a[href*='/storage']"
                )
                if not link:
                    continue

                href = link.get_attribute("href") or ""
                if href.startswith("/"):
                    href = f"https://www.storagetreasures.com{href}"
                url = href.split("?")[0]

                if url in seen:
                    continue
                seen.add(url)

                text = card.inner_text().strip()
                lines = [l.strip() for l in text.split("\n") if l.strip()]

                title = lines[0] if lines else ""
                description = " | ".join(lines[1:5]) if len(lines) > 1 else ""

                # Find date
                auction_date = ""
                for line in lines:
                    if re.search(r'\b\d{1,2}/\d{1,2}\b|\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b', line, re.I):
                        auction_date = line
                        break

                # Find location
                location = ""
                for line in lines:
                    if re.search(r'\b(TX|Texas|Street|Ave|Blvd|Rd)\b', line, re.I):
                        location = line
                        break

                listings.append({
                    "url": url,
                    "platform": PLATFORM,
                    "title": title[:200],
                    "description": f"{description} | Date: {auction_date}".strip(" |"),
                    "price": None,
                    "location": location,
                    "posted_date": auction_date,
                })
            except Exception:
                continue
    except Exception as e:
        logger.warning("Error extracting StorageTreasures listings: %s", e)

    return listings


def scrape_all() -> list[dict]:
    """Scrape StorageTreasures with Playwright."""
    all_listings: list[dict] = []
    seen_urls: set[str] = set()

    search_url = (
        f"https://www.storagetreasures.com/auctions/search"
        f"?zip={ZIP_CODE}&radius={RADIUS_MILES}"
    )

    try:
        with launch_browser() as (browser, ctx, page):
            logger.info(
                "  StorageTreasures → zip %s, %d mi radius",
                ZIP_CODE, RADIUS_MILES
            )

            try:
                page.goto(search_url,
                          wait_until="domcontentloaded", timeout=30000)
            except Exception as e:
                logger.warning("StorageTreasures page load failed: %s", e)
                return []

            short_delay()
            results = _extract_listings(page)

            for item in results:
                url = item.get("url", "")
                if url and url not in seen_urls:
                    seen_urls.add(url)
                    all_listings.append(item)

    except Exception as e:
        logger.error("StorageTreasures scraper error: %s", e)

    logger.info(
        "StorageTreasures scrape complete — %d auctions found",
        len(all_listings)
    )
    return all_listings
