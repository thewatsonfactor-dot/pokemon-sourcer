"""Shared Playwright browser helpers.

Centralises browser launch, proxy config, stealth settings, and
human-like delay logic so every scraper stays consistent.
"""

from __future__ import annotations

import logging
import os
import random
import time
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger(__name__)

# Persistent browser state directory (cookies, localStorage, etc.)
STATE_DIR = Path(__file__).parent.parent / ".browser_state"
FB_STATE_DIR = STATE_DIR / "facebook"

# Human-like timing defaults
DEFAULT_DELAY_MIN = 15
DEFAULT_DELAY_MAX = 45


def human_delay(min_s: float = DEFAULT_DELAY_MIN,
                max_s: float = DEFAULT_DELAY_MAX) -> None:
    """Sleep a random duration to mimic a real person browsing."""
    duration = random.uniform(min_s, max_s)
    time.sleep(duration)


def short_delay() -> None:
    """Short pause between page actions (scrolling, clicking)."""
    time.sleep(random.uniform(2.0, 5.0))


def medium_delay() -> None:
    """Medium pause between searches on the same platform."""
    time.sleep(random.uniform(8.0, 18.0))


def _proxy_settings() -> dict | None:
    """Build Playwright proxy dict from PROXY_URL env var."""
    proxy_url = os.environ.get("PROXY_URL")
    if not proxy_url:
        return None
    return {"server": proxy_url}


@contextmanager
def launch_browser(headless: bool = True, slow_mo: int = 0,
                   state_dir: Path | None = None):
    """Context manager that yields a Playwright (browser, context, page) tuple.

    Usage::

        with launch_browser() as (browser, context, page):
            page.goto("https://example.com")
            ...

    The browser is automatically closed on exit.
    """
    from playwright.sync_api import sync_playwright

    pw = sync_playwright().start()

    try:
        launch_args = {
            "headless": headless,
            "slow_mo": slow_mo,
            "args": [
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
            ],
        }

        proxy = _proxy_settings()
        if proxy:
            launch_args["proxy"] = proxy
            logger.info("Using proxy: %s", proxy["server"])

        browser = pw.chromium.launch(**launch_args)

        # Context with stealth-ish settings
        ctx_args: dict = {
            "viewport": {"width": 1366, "height": 768},
            "user_agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "locale": "en-US",
            "timezone_id": "America/Chicago",
        }

        # Load saved state if provided
        if state_dir and state_dir.exists():
            ctx_args["storage_state"] = str(state_dir / "state.json")

        context = browser.new_context(**ctx_args)

        # Stealth: remove navigator.webdriver flag
        context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {
                get: () => undefined
            });
        """)

        page = context.new_page()

        yield browser, context, page

    finally:
        try:
            # Save state if state_dir specified
            if state_dir:
                state_dir.mkdir(parents=True, exist_ok=True)
                context.storage_state(path=str(state_dir / "state.json"))
            context.close()
            browser.close()
        except Exception:
            pass
        pw.stop()


def scroll_page(page, times: int = 3) -> None:
    """Scroll down the page to trigger lazy-loaded content."""
    for _ in range(times):
        page.evaluate("window.scrollBy(0, window.innerHeight)")
        time.sleep(random.uniform(1.0, 2.5))
