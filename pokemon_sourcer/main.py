"""Pokémon Card AI Sourcing Pipeline — multi-platform entry point.

Run:
    python main.py

Schedules:
    All scrapers        — daily at 9:00 AM
    Shop Deal Analyzer  — daily at 10:00 AM
    Excel Export        — after every scraper run

Press Ctrl+C to stop.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Callable

import requests
import schedule
from dotenv import load_dotenv

load_dotenv(override=True)

from db.database import (
    init_db,
    is_duplicate,
    mark_sms_sent,
    save_listing,
    update_score,
)
from scorer.claude_scorer import score_listing
from alerts.twilio_alert import SMS_SCORE_THRESHOLD, send_sms_alert

# ── Logging ────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


# ── Scraper registry ──────────────────────────────────────────────────────────
# Each entry: (name, import_path, has_enrich_step)
# Scrapers that fail to import are silently skipped.

def _load_scrapers() -> dict[str, dict]:
    """Dynamically load all available scrapers."""
    registry = {}

    scrapers = [
        ("craigslist",        "scraper.craigslist"),
        ("facebook",          "scraper.facebook"),
        ("offerup",           "scraper.offerup_pw"),
        ("mercari",           "scraper.mercari_pw"),
        ("ebay",              "scraper.ebay_pw"),
        ("estatesales",       "scraper.estatesales_pw"),
        ("storage_treasures", "scraper.storage_treasures_pw"),
        ("auctionzip",        "scraper.auctionzip"),
        ("shop_closings",     "scraper.shop_closings"),
        ("local_shops",       "scraper.local_shops"),
    ]

    for name, module_path in scrapers:
        try:
            mod = __import__(module_path, fromlist=["scrape_all"])
            registry[name] = {
                "scrape_all": mod.scrape_all,
                "enrich": getattr(mod, "enrich_listing", None),
            }
            logger.info("  Loaded scraper: %s", name)
        except ImportError as e:
            logger.warning("  Scraper %s unavailable: %s", name, e)
        except Exception as e:
            logger.error("  Scraper %s failed to load: %s", name, e)

    return registry


# ── Core pipeline logic ───────────────────────────────────────────────────────


def _process_listings(
    platform_name: str,
    raw_listings: list[dict],
    enrich_fn: Callable | None = None,
) -> tuple[int, int, int]:
    """Deduplicate, enrich, persist, score, and alert.

    Returns (new_count, scored_count, alerted_count).
    """
    # Deduplicate
    new_listings = [l for l in raw_listings if not is_duplicate(l["url"])]
    skipped = len(raw_listings) - len(new_listings)

    if skipped:
        logger.info("  Dedup: %d new, %d already seen", len(new_listings), skipped)

    if not new_listings:
        return 0, 0, 0

    # Enrich (only Craigslist has detail-page enrichment for now)
    if enrich_fn:
        logger.info("  Enriching %d listings with detail pages...", len(new_listings))
        session = requests.Session()
        enriched = []
        for listing in new_listings:
            try:
                enriched.append(enrich_fn(listing, session))
            except Exception as e:
                logger.warning("  Enrich failed: %s", e)
                enriched.append(listing)
    else:
        enriched = new_listings

    # Persist
    for listing in enriched:
        save_listing(listing)

    # Score with Claude
    scored = 0
    alerted = 0

    for listing in enriched:
        url = listing["url"]
        short_title = (listing.get("title") or "")[:55]

        score_data = score_listing(listing)
        if score_data is None:
            logger.warning("  Score failed: %s", short_title)
            continue

        update_score(url, score_data)
        scored += 1

        total = score_data["total_score"]
        action = score_data["recommended_action"]
        platform_tag = (listing.get("platform") or platform_name).upper()[:6]
        logger.info(
            "  %3d/100 %-14s [%s] %s",
            total,
            f"[{action}]",
            platform_tag,
            short_title,
        )

        # SMS alert for high scores OR urgent auctions
        is_urgent = listing.get("is_urgent", False)
        if total >= SMS_SCORE_THRESHOLD or is_urgent:
            if is_urgent:
                logger.info("  *** URGENT AUCTION — sending SMS regardless of score ***")
            sent = send_sms_alert(listing, score_data)
            if sent:
                mark_sms_sent(url)
                alerted += 1

    return len(new_listings), scored, alerted


def _export_results() -> None:
    """Export results to Excel after a run."""
    try:
        from export_results import export_to_excel
        path = export_to_excel()
        logger.info("Excel export: %s", path)
    except Exception as e:
        logger.warning("Excel export failed: %s", e)


def run_scraper(name: str, scraper: dict) -> None:
    """Run a single platform scraper through the full pipeline."""
    started = datetime.now(timezone.utc)
    logger.info("─" * 64)
    logger.info("Scraping: %s  (%s UTC)", name.upper(), started.strftime("%H:%M:%S"))
    logger.info("─" * 64)

    try:
        raw_listings = scraper["scrape_all"]()
    except Exception as e:
        logger.error("[%s] Scrape FAILED: %s", name, e)
        return

    logger.info("[%s] Found %d listings", name, len(raw_listings))

    if raw_listings:
        new, scored, alerted = _process_listings(
            name, raw_listings, enrich_fn=scraper.get("enrich"),
        )
        elapsed = (datetime.now(timezone.utc) - started).total_seconds()
        logger.info(
            "[%s] Done in %.0fs — New: %d | Scored: %d | SMS: %d",
            name, elapsed, new, scored, alerted,
        )

    # Export after each scraper run
    _export_results()


# ── Scheduled runner factories ────────────────────────────────────────────────


def _run_shop_analyzer() -> None:
    """Run the daily shop deal analyzer — scans card shop websites for underpriced cards."""
    logger.info("─" * 64)
    logger.info("SHOP DEAL ANALYZER — Daily scan  (%s UTC)",
                datetime.now(timezone.utc).strftime("%H:%M:%S"))
    logger.info("─" * 64)
    try:
        from analyze_shops import analyze_shops
        path = analyze_shops()
        if path:
            logger.info("Shop deal report: %s", path)
        else:
            logger.info("No deals found today")
    except Exception as e:
        logger.error("Shop deal analyzer failed: %s", e)


def _make_runner(name: str, scraper: dict) -> Callable:
    """Create a no-arg callable for the scheduler."""
    def runner():
        run_scraper(name, scraper)
    runner.__name__ = f"run_{name}"
    return runner


# ── Entry point ────────────────────────────────────────────────────────────────


def main() -> None:
    logger.info("=" * 64)
    logger.info("Pokémon Card Sourcing Pipeline — Multi-Platform")
    logger.info("=" * 64)

    init_db()
    scrapers = _load_scrapers()

    if not scrapers:
        logger.error("No scrapers loaded! Check scraper/ directory.")
        return

    # ── Run all scrapers immediately on startup ───────────────────────────────
    logger.info("Running initial scrape across all %d platforms...", len(scrapers))
    for name, scraper in scrapers.items():
        run_scraper(name, scraper)

    # Run shop deal analyzer after initial scrape
    _run_shop_analyzer()

    # ── Schedule recurring runs ───────────────────────────────────────────────
    # All scrapers run once daily at 9:00 AM
    for name in scrapers:
        schedule.every().day.at("09:00").do(_make_runner(name, scrapers[name]))

    # Shop Deal Analyzer — daily at 10:00 AM (after scrapers finish)
    schedule.every().day.at("10:00").do(_run_shop_analyzer)

    logger.info("=" * 64)
    logger.info("All scrapers scheduled — daily at 9:00 AM")
    logger.info("  Shop Deal Report:  daily at 10:00 AM")
    logger.info("  Excel export:      after every scraper run")
    logger.info("=" * 64)
    logger.info("Ctrl+C to stop.")

    try:
        while True:
            schedule.run_pending()
            time.sleep(30)
    except KeyboardInterrupt:
        logger.info("Stopped by user.")


if __name__ == "__main__":
    main()
