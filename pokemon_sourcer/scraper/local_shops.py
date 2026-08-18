"""Local card shop inventory scanner — finds deals on shop websites.

Reads shops.json for a list of shop URLs. For each shop, it:
1. Detects the e-commerce platform (Shopify, WooCommerce, SquareSpace, etc.)
2. Tries to pull structured product data (JSON APIs)
3. Falls back to HTML parsing for product listings
4. Looks for sale/clearance/deal keywords and pricing
5. Returns individual product listings with prices for scoring

shops.json format:
[
  {
    "name": "Card House SA",
    "city": "San Antonio",
    "url": "https://example-cardshop.com/",
    "type": "inventory"
  }
]
"""

from __future__ import annotations

import json
import logging
import random
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

PLATFORM = "local_shop"
SHOPS_FILE = Path(__file__).parent.parent / "shops.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/json,*/*;q=0.8",
}

DELAY_MIN = 3.0
DELAY_MAX = 7.0

# Keywords that indicate Pokemon cards (not merch/plush/games)
CARD_KEYWORDS = re.compile(
    r"pokemon.{0,20}(card|tcg|booster|pack|box|tin|etb|elite|single|holo|rare|"
    r"base set|jungle|fossil|team rocket|gym|neo|expedition|aquapolis|skyridge|"
    r"1st edition|shadowless|wotc|gx|ex|vmax|vstar|charizard|pikachu|blastoise|"
    r"venusaur|mewtwo|sealed|graded|psa|cgc|bgs|lot|collection|binder|bulk)",
    re.IGNORECASE,
)

# Keywords that signal deals
DEAL_KEYWORDS = re.compile(
    r"sale|clearance|discount|% off|\d+% off|markdown|reduced|deal|special|"
    r"closeout|liquidat|going out|closing|blowout|bundle|save|was \$|reg \$|"
    r"compare at|price drop|limited time|while supplies|buy \d+ get",
    re.IGNORECASE,
)

# Price extraction
PRICE_RE = re.compile(r"\$\s*(\d{1,6}(?:\.\d{2})?)")


def _sleep() -> None:
    time.sleep(random.uniform(DELAY_MIN, DELAY_MAX))


def _load_shops() -> list[dict]:
    """Load shop configs from shops.json."""
    if not SHOPS_FILE.exists():
        logger.info("No shops.json found — skipping local shop monitor")
        return []
    try:
        with open(SHOPS_FILE) as f:
            shops = json.load(f)
        if not isinstance(shops, list):
            logger.error("shops.json must be a JSON array")
            return []
        return shops
    except (json.JSONDecodeError, OSError) as e:
        logger.error("Failed to load shops.json: %s", e)
        return []


def _extract_price(text: str) -> str | None:
    """Pull the first dollar amount from text."""
    m = PRICE_RE.search(text or "")
    return f"${m.group(1)}" if m else None


def _is_on_sale(text: str) -> bool:
    """Check if text indicates a sale or deal."""
    return bool(DEAL_KEYWORDS.search(text or ""))


# ── Shopify-specific scraping ──────────────────────────────────────────


def _try_shopify_json(base_url: str, session: requests.Session, shop_name: str) -> list[dict]:
    """Try Shopify /products.json endpoint for structured product data."""
    parsed = urlparse(base_url)
    products_url = f"{parsed.scheme}://{parsed.netloc}/products.json?limit=50"

    try:
        resp = session.get(products_url, headers=HEADERS, timeout=15)
        if resp.status_code != 200:
            return []
        data = resp.json()
    except Exception:
        return []

    products = data.get("products", [])
    if not products:
        return []

    logger.info("      Shopify API: %d products found", len(products))
    listings = []

    for product in products:
        title = product.get("title", "")
        body = product.get("body_html", "") or ""
        product_type = product.get("product_type", "")
        tags = " ".join(product.get("tags", []))
        combined_text = f"{title} {body} {product_type} {tags}"

        # Only include Pokemon card products
        if not CARD_KEYWORDS.search(combined_text):
            continue

        variants = product.get("variants", [])
        if not variants:
            continue

        # Get the cheapest variant
        prices = []
        compare_prices = []
        for v in variants:
            try:
                p = float(v.get("price", "0"))
                if p > 0:
                    prices.append(p)
            except (ValueError, TypeError):
                pass
            try:
                cp = float(v.get("compare_at_price") or "0")
                if cp > 0:
                    compare_prices.append(cp)
            except (ValueError, TypeError):
                pass

        if not prices:
            continue

        best_price = min(prices)
        on_sale = False
        sale_info = ""

        if compare_prices:
            original = max(compare_prices)
            if original > best_price:
                discount = round((1 - best_price / original) * 100)
                on_sale = True
                sale_info = f" (was ${original:.2f}, {discount}% off!)"

        available = any(v.get("available", True) for v in variants)
        if not available:
            continue

        handle = product.get("handle", "")
        product_url = f"{parsed.scheme}://{parsed.netloc}/products/{handle}" if handle else base_url

        # Clean up body HTML for description
        body_soup = BeautifulSoup(body, "lxml")
        body_text = body_soup.get_text(separator=" ", strip=True)[:300]

        listing_title = f"[{shop_name}] {title}"
        if on_sale:
            listing_title += f" - SALE{sale_info}"

        listings.append({
            "url": product_url,
            "platform": PLATFORM,
            "title": listing_title,
            "description": (
                f"Shop: {shop_name} | Price: ${best_price:.2f}{sale_info}\n"
                f"Type: {product_type} | Tags: {tags[:100]}\n"
                f"{body_text}"
            ),
            "price": f"${best_price:.2f}",
            "location": shop_name,
            "posted_date": product.get("published_at", "")[:10],
        })

    return listings


def _try_shopify_collections(base_url: str, session: requests.Session, shop_name: str) -> list[dict]:
    """Try common Shopify collection pages for Pokemon products."""
    parsed = urlparse(base_url)
    collection_paths = [
        "/collections/pokemon",
        "/collections/pokemon-tcg",
        "/collections/pokemon-cards",
        "/collections/pokemon-singles",
        "/collections/pokemon-sealed",
        "/collections/sale",
        "/collections/clearance",
        "/collections/deals",
    ]

    all_listings = []
    for path in collection_paths:
        coll_url = f"{parsed.scheme}://{parsed.netloc}{path}.json"
        try:
            resp = session.get(coll_url, headers=HEADERS, timeout=10)
            if resp.status_code != 200:
                continue
            data = resp.json()
            products = data.get("products", [])
            if not products:
                continue
            logger.info("      Shopify collection %s: %d products", path, len(products))

            for product in products[:30]:  # cap per collection
                title = product.get("title", "")
                combined = f"{title} {product.get('product_type', '')} {' '.join(product.get('tags', []))}"
                if not CARD_KEYWORDS.search(combined):
                    continue

                variants = product.get("variants", [])
                prices = []
                for v in variants:
                    try:
                        p = float(v.get("price", "0"))
                        if p > 0:
                            prices.append(p)
                    except (ValueError, TypeError):
                        pass

                best_price = min(prices) if prices else 0
                handle = product.get("handle", "")
                product_url = f"{parsed.scheme}://{parsed.netloc}/products/{handle}" if handle else base_url

                all_listings.append({
                    "url": product_url,
                    "platform": PLATFORM,
                    "title": f"[{shop_name}] {title}",
                    "description": f"Shop: {shop_name} | Collection: {path} | Price: ${best_price:.2f}",
                    "price": f"${best_price:.2f}" if best_price else None,
                    "location": shop_name,
                    "posted_date": product.get("published_at", "")[:10],
                })

            _sleep()
        except Exception:
            continue

    return all_listings


# ── HTML fallback scraping ─────────────────────────────────────────────


def _scrape_html_products(url: str, session: requests.Session, shop_name: str) -> list[dict]:
    """Scrape product listings from HTML when no API is available."""
    try:
        resp = session.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
    except requests.exceptions.RequestException as e:
        logger.warning("Failed to fetch %s: %s", shop_name, e)
        return []

    soup = BeautifulSoup(resp.text, "lxml")
    listings = []

    # Try many common product card selectors
    product_selectors = [
        ".product-card", ".product-item", ".product",
        ".grid-product", ".product-block", ".productCard",
        ".card-item", "[class*='ProductCard']", "[class*='product-card']",
        ".item-card", ".inventory-item", ".listing",
        ".grid__item", ".collection-product",
        "li[class*='product']", "div[class*='product']",
        ".woocommerce-loop-product__link",  # WooCommerce
        ".sqs-block-product",  # SquareSpace
    ]

    products_found = []
    for selector in product_selectors:
        found = soup.select(selector)
        if found and len(found) >= 2:  # at least 2 products to be a real product grid
            products_found = found
            break

    if not products_found:
        # Last resort: look for any element with both a link and a price
        all_text = soup.get_text(separator=" ", strip=True)
        if CARD_KEYWORDS.search(all_text):
            # Check if there are deal keywords on the page
            page_has_deals = _is_on_sale(all_text)
            title = f"[{shop_name}] Pokemon inventory detected"
            if page_has_deals:
                title = f"[{shop_name}] SALE/DEALS detected on Pokemon inventory!"

            listings.append({
                "url": url,
                "platform": PLATFORM,
                "title": title,
                "description": (
                    f"Shop: {shop_name}\n"
                    f"Deals detected: {'YES' if page_has_deals else 'No'}\n"
                    f"Page preview: {all_text[:500]}"
                ),
                "price": None,
                "location": shop_name,
                "posted_date": "",
            })
        return listings

    for product in products_found:
        product_text = product.get_text(separator=" ", strip=True)

        # Skip non-Pokemon products
        if not CARD_KEYWORDS.search(product_text):
            continue

        # Extract link
        link = product.select_one("a[href]")
        if not link:
            link = product.find_parent("a")
        product_url = ""
        if link:
            href = link.get("href", "")
            if href.startswith("/"):
                product_url = urljoin(url, href)
            elif href.startswith("http"):
                product_url = href

        # Extract title
        title_el = product.select_one(
            "h2, h3, h4, .title, .name, .product-title, "
            ".product-name, [class*='title'], [class*='name']"
        )
        title = title_el.get_text(strip=True) if title_el else product_text[:100]

        # Extract prices (current and compare/original)
        price_els = product.select(
            ".price, [class*='price'], .money, .amount, "
            "[class*='Price'], [class*='cost'], .woocommerce-Price-amount"
        )
        prices_text = " ".join(el.get_text(strip=True) for el in price_els)
        price = _extract_price(prices_text) or _extract_price(product_text)

        # Check for sale indicators
        on_sale = _is_on_sale(product_text) or product.select_one(
            ".sale, .on-sale, [class*='sale'], .badge--sale, .compare-price, "
            ".was-price, .original-price, s, del, strike"
        ) is not None

        listing_title = f"[{shop_name}] {title}"
        if on_sale:
            listing_title += " - ON SALE"

        listings.append({
            "url": product_url or url,
            "platform": PLATFORM,
            "title": listing_title,
            "description": (
                f"Shop: {shop_name} | On sale: {'YES' if on_sale else 'No'}\n"
                f"Product text: {product_text[:300]}"
            ),
            "price": price,
            "location": shop_name,
            "posted_date": "",
        })

    return listings


def _scan_for_sale_pages(base_url: str, session: requests.Session, shop_name: str) -> list[dict]:
    """Look for sale/clearance/deal pages on the shop site."""
    try:
        resp = session.get(base_url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
    except requests.exceptions.RequestException:
        return []

    soup = BeautifulSoup(resp.text, "lxml")
    sale_links = []

    # Find links to sale/clearance pages
    for link in soup.select("a[href]"):
        href = link.get("href", "").lower()
        text = link.get_text(strip=True).lower()
        combined = f"{href} {text}"

        if any(word in combined for word in [
            "sale", "clearance", "deal", "special", "discount",
            "closeout", "liquidat", "blowout", "markdown",
        ]):
            full_url = urljoin(base_url, link.get("href", ""))
            if full_url not in sale_links and urlparse(full_url).netloc == urlparse(base_url).netloc:
                sale_links.append(full_url)

    if not sale_links:
        return []

    logger.info("      Found %d sale/clearance pages", len(sale_links))
    all_listings = []

    for sale_url in sale_links[:3]:  # cap at 3 sale pages
        _sleep()
        results = _scrape_html_products(sale_url, session, f"{shop_name} SALE")
        all_listings.extend(results)

    return all_listings


# ── Main entry point ───────────────────────────────────────────────────


def _scrape_shop(shop: dict, session: requests.Session) -> list[dict]:
    """Scrape a single shop for Pokemon card deals."""
    name = shop.get("name", "Unknown Shop")
    url = shop.get("url", "")

    if not url:
        return []

    all_listings = []

    # Strategy 1: Try Shopify JSON API (many card shops use Shopify)
    shopify_listings = _try_shopify_json(url, session, name)
    if shopify_listings:
        logger.info("      %s: %d products via Shopify API", name, len(shopify_listings))
        all_listings.extend(shopify_listings)
    else:
        # Strategy 1b: Try Shopify collections
        collection_listings = _try_shopify_collections(url, session, name)
        if collection_listings:
            logger.info("      %s: %d products via Shopify collections", name, len(collection_listings))
            all_listings.extend(collection_listings)

    # Strategy 2: HTML scrape the main URL
    html_listings = _scrape_html_products(url, session, name)
    all_listings.extend(html_listings)

    # Strategy 3: Look for sale/clearance pages
    sale_listings = _scan_for_sale_pages(url, session, name)
    if sale_listings:
        logger.info("      %s: %d items on sale/clearance pages", name, len(sale_listings))
        all_listings.extend(sale_listings)

    return all_listings


def scrape_all() -> list[dict]:
    """Scrape all configured local shops. Returns deduplicated listings."""
    shops = _load_shops()
    if not shops:
        return []

    session = requests.Session()
    all_listings: list[dict] = []
    seen_urls: set[str] = set()

    logger.info("  Scanning %d local card shops for deals", len(shops))
    for shop in shops:
        name = shop.get("name", "Unknown")
        logger.info("    Shop: %s (%s)", name, shop.get("url", ""))
        _sleep()

        try:
            results = _scrape_shop(shop, session)
        except Exception as e:
            logger.error("Error scraping shop %s: %s", name, e)
            continue

        new_count = 0
        for item in results:
            item_url = item.get("url", "")
            if item_url and item_url not in seen_urls:
                seen_urls.add(item_url)
                all_listings.append(item)
                new_count += 1

        if new_count:
            logger.info("    → %s: %d Pokemon card listings found", name, new_count)
        else:
            logger.info("    → %s: no Pokemon card listings detected", name)

    logger.info("Local shops scan complete — %d total listings", len(all_listings))
    return all_listings
