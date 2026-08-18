"""Shop Deal Analyzer — scans card shop websites for underpriced cards.

Pulls inventory from all configured shops, runs each product through
Claude to estimate market value and grading potential, then exports
a ranked spreadsheet of the best deals.

Usage:
    python analyze_shops.py                  # scan all shops
    python analyze_shops.py --shop "Mothership"  # scan one shop
    python analyze_shops.py --export-only    # just re-export from DB
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env", override=True)

from scraper.local_shops import scrape_all, _load_shops, _scrape_shop, _sleep
from scorer.shop_deal_scorer import score_shop_product

import requests
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent / "pokemon_sourcer.db"
EXPORT_DIR = Path(__file__).parent / "exports"

# ── Database ────────────────────────────────────────────────────────────

SHOP_DEALS_SCHEMA = """
CREATE TABLE IF NOT EXISTS shop_deals (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    url                   TEXT UNIQUE NOT NULL,
    shop_name             TEXT,
    product_title         TEXT,
    shop_price            REAL,
    product_type          TEXT,
    set_name              TEXT,
    era                   TEXT,
    estimated_market_value REAL,
    percent_of_market     INTEGER,
    is_good_deal          INTEGER,
    worth_grading         INTEGER,
    psa10_value           REAL,
    grading_cost          REAL,
    grading_roi           REAL,
    buy_flip_profit       REAL,
    grade_sell_profit      REAL,
    best_strategy         TEXT,
    deal_score            INTEGER,
    reason                TEXT,
    raw_json              TEXT,
    analyzed_at           TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_shop_deals_score ON shop_deals(deal_score);
CREATE INDEX IF NOT EXISTS idx_shop_deals_pct ON shop_deals(percent_of_market);
"""


def init_shop_db():
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SHOP_DEALS_SCHEMA)
    conn.close()


def save_shop_deal(url: str, product: dict, analysis: dict):
    """Save a scored shop product to the database."""
    conn = sqlite3.connect(DB_PATH)
    try:
        grading = analysis.get("grading_potential", {})
        profit = analysis.get("profit_potential", {})

        conn.execute("""
            INSERT OR REPLACE INTO shop_deals (
                url, shop_name, product_title, shop_price,
                product_type, set_name, era,
                estimated_market_value, percent_of_market, is_good_deal,
                worth_grading, psa10_value, grading_cost, grading_roi,
                buy_flip_profit, grade_sell_profit, best_strategy,
                deal_score, reason, raw_json, analyzed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            url,
            product.get("location", ""),
            analysis.get("product_name") or product.get("title", ""),
            analysis.get("shop_price"),
            analysis.get("product_type"),
            analysis.get("set_name"),
            analysis.get("era"),
            analysis.get("estimated_market_value"),
            analysis.get("percent_of_market"),
            1 if analysis.get("is_good_deal") else 0,
            1 if grading.get("worth_grading") else 0,
            grading.get("estimated_psa10_value"),
            grading.get("grading_cost"),
            grading.get("grading_roi"),
            profit.get("buy_and_flip_profit"),
            profit.get("grade_and_sell_profit"),
            profit.get("best_strategy"),
            analysis.get("deal_score", 0),
            analysis.get("reason"),
            json.dumps(analysis),
            datetime.now(timezone.utc).isoformat(),
        ))
        conn.commit()
    except Exception as e:
        logger.error("Failed to save deal: %s", e)
        conn.rollback()
    finally:
        conn.close()


# ── Export ──────────────────────────────────────────────────────────────


def _deal_fill(score):
    if score is None:
        return PatternFill()
    if score >= 85:
        return PatternFill(start_color="22C55E", end_color="22C55E", fill_type="solid")
    if score >= 70:
        return PatternFill(start_color="4ADE80", end_color="4ADE80", fill_type="solid")
    if score >= 60:
        return PatternFill(start_color="FDE68A", end_color="FDE68A", fill_type="solid")
    return PatternFill()


def _pct_fill(pct):
    if pct is None:
        return PatternFill()
    if pct <= 70:
        return PatternFill(start_color="22C55E", end_color="22C55E", fill_type="solid")
    if pct <= 85:
        return PatternFill(start_color="4ADE80", end_color="4ADE80", fill_type="solid")
    if pct <= 95:
        return PatternFill(start_color="FDE68A", end_color="FDE68A", fill_type="solid")
    return PatternFill()


def export_shop_deals(output_path: str | None = None) -> str:
    """Export shop deals to a formatted Excel spreadsheet sorted by best deals."""
    EXPORT_DIR.mkdir(exist_ok=True)

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    rows = conn.execute("""
        SELECT * FROM shop_deals
        WHERE deal_score > 0
        ORDER BY percent_of_market ASC, deal_score DESC
    """).fetchall()
    conn.close()

    if not rows:
        logger.warning("No shop deals to export")
        return ""

    deals = [dict(r) for r in rows]

    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    filepath = Path(output_path) if output_path else EXPORT_DIR / f"shop_deals_{timestamp}.xlsx"

    wb = Workbook()

    # ── Sheet 1: Best Deals ─────────────────────────────────────────
    ws = wb.active
    ws.title = "Best Deals"

    columns = [
        ("% Market", 10),
        ("Deal Score", 10),
        ("Shop", 22),
        ("Product", 45),
        ("Set", 20),
        ("Era", 12),
        ("Shop Price", 12),
        ("Market Value", 12),
        ("You Save", 12),
        ("Strategy", 15),
        ("Worth Grading?", 14),
        ("PSA 10 Value", 12),
        ("Grade Profit", 12),
        ("Grading ROI%", 12),
        ("Reason", 50),
        ("URL", 45),
    ]

    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
    thin_border = Border(
        left=Side(style="thin"), right=Side(style="thin"),
        top=Side(style="thin"), bottom=Side(style="thin"),
    )

    for col_idx, (name, width) in enumerate(columns, 1):
        cell = ws.cell(row=1, column=col_idx, value=name)
        cell.font = header_font
        cell.fill = header_fill
        cell.border = thin_border
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    for row_idx, deal in enumerate(deals, 2):
        pct = deal.get("percent_of_market")
        score = deal.get("deal_score")
        shop_price = deal.get("shop_price") or 0
        market_val = deal.get("estimated_market_value") or 0
        savings = market_val - shop_price if market_val and shop_price else 0

        row_data = [
            f"{pct}%" if pct else "",
            score,
            deal.get("shop_name", ""),
            deal.get("product_title", ""),
            deal.get("set_name", ""),
            deal.get("era", ""),
            f"${shop_price:.2f}" if shop_price else "",
            f"${market_val:.2f}" if market_val else "",
            f"${savings:.2f}" if savings > 0 else "",
            deal.get("best_strategy", ""),
            "YES" if deal.get("worth_grading") else "No",
            f"${deal['psa10_value']:.0f}" if deal.get("psa10_value") else "",
            f"${deal['grade_sell_profit']:.0f}" if deal.get("grade_sell_profit") else "",
            f"{deal['grading_roi']:.0f}%" if deal.get("grading_roi") else "",
            deal.get("reason", ""),
            deal.get("url", ""),
        ]

        for col_idx, value in enumerate(row_data, 1):
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.border = thin_border
            cell.alignment = Alignment(vertical="top", wrap_text=True)

        # Color % of market
        ws.cell(row=row_idx, column=1).fill = _pct_fill(pct)
        ws.cell(row=row_idx, column=1).font = Font(bold=True, size=12)

        # Color deal score
        ws.cell(row=row_idx, column=2).fill = _deal_fill(score)
        ws.cell(row=row_idx, column=2).font = Font(bold=True, size=12)

        # Highlight grading worthy
        if deal.get("worth_grading"):
            ws.cell(row=row_idx, column=11).fill = PatternFill(
                start_color="22C55E", end_color="22C55E", fill_type="solid"
            )

        # URL hyperlink
        url_cell = ws.cell(row=row_idx, column=16)
        if url_cell.value:
            url_cell.hyperlink = str(url_cell.value)
            url_cell.font = Font(color="0563C1", underline="single")

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    # ── Sheet 2: Grading Opportunities ──────────────────────────────
    ws2 = wb.create_sheet("Grading Opportunities")

    grading_deals = [d for d in deals if d.get("worth_grading")]
    grading_deals.sort(key=lambda x: x.get("grading_roi") or 0, reverse=True)

    grade_cols = [
        ("Grading ROI%", 12),
        ("Product", 45),
        ("Set", 20),
        ("Shop Price", 12),
        ("PSA 10 Value", 14),
        ("Grading Cost", 12),
        ("Net Profit", 12),
        ("Difficulty", 12),
        ("Shop", 22),
        ("URL", 40),
    ]

    for col_idx, (name, width) in enumerate(grade_cols, 1):
        cell = ws2.cell(row=1, column=col_idx, value=name)
        cell.font = header_font
        cell.fill = header_fill
        cell.border = thin_border
        ws2.column_dimensions[get_column_letter(col_idx)].width = width

    for row_idx, deal in enumerate(grading_deals, 2):
        row_data = [
            f"{deal.get('grading_roi', 0):.0f}%" if deal.get("grading_roi") else "",
            deal.get("product_title", ""),
            deal.get("set_name", ""),
            f"${deal.get('shop_price', 0):.2f}",
            f"${deal.get('psa10_value', 0):.0f}" if deal.get("psa10_value") else "",
            f"${deal.get('grading_cost', 0):.0f}" if deal.get("grading_cost") else "",
            f"${deal.get('grade_sell_profit', 0):.0f}" if deal.get("grade_sell_profit") else "",
            deal.get("raw_json", ""),
            deal.get("shop_name", ""),
            deal.get("url", ""),
        ]

        # Extract grade difficulty from raw_json
        try:
            raw = json.loads(deal.get("raw_json", "{}"))
            difficulty = raw.get("grading_potential", {}).get("grade_difficulty", "")
            row_data[7] = difficulty
        except Exception:
            row_data[7] = ""

        for col_idx, value in enumerate(row_data, 1):
            cell = ws2.cell(row=row_idx, column=col_idx, value=value)
            cell.border = thin_border

        # URL hyperlink
        url_cell = ws2.cell(row=row_idx, column=10)
        if url_cell.value:
            url_cell.hyperlink = str(url_cell.value)
            url_cell.font = Font(color="0563C1", underline="single")

    ws2.freeze_panes = "A2"
    if grading_deals:
        ws2.auto_filter.ref = ws2.dimensions

    # ── Sheet 3: Summary ────────────────────────────────────────────
    ws3 = wb.create_sheet("Summary")
    ws3["A1"] = "Shop Deal Analysis Summary"
    ws3["A1"].font = Font(bold=True, size=14)

    ws3["A3"] = "Generated:"
    ws3["B3"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    ws3["A4"] = "Total Products Analyzed:"
    ws3["B4"] = len(deals)
    ws3["A5"] = "Good Deals (<=90% market):"
    ws3["B5"] = sum(1 for d in deals if d.get("is_good_deal"))
    ws3["A6"] = "Worth Grading:"
    ws3["B6"] = len(grading_deals)

    ws3["A8"] = "TOP CARDS TO BUY & GRADE:"
    ws3["A8"].font = Font(bold=True, size=12)

    ws3["A9"] = "These card types have the highest grading ROI:"
    ws3["A10"] = "1. 1st Edition Base Set holos → PSA 10 = 10-50x raw price"
    ws3["A11"] = "2. Crystal cards (Aquapolis/Skyridge) → PSA 10 = 5-15x"
    ws3["A12"] = "3. Gold Star cards → PSA 10 = 5-15x"
    ws3["A13"] = "4. Shining cards (Neo Rev/Destiny) → PSA 10 = 5-10x"
    ws3["A14"] = "5. E-reader holos (Expedition/Aquapolis/Skyridge) → PSA 10 = 3-8x"
    ws3["A15"] = "6. Shadowless Base Set holos → PSA 10 = 5-20x"
    ws3["A16"] = "7. Japanese exclusive promos → PSA 10 = 3-8x"
    ws3["A17"] = "8. Alt Art / Illustration Rare (modern) → PSA 10 = 2-5x"

    ws3.column_dimensions["A"].width = 55
    ws3.column_dimensions["B"].width = 15

    wb.save(str(filepath))
    return str(filepath)


# ── Main ────────────────────────────────────────────────────────────────


def analyze_shops(shop_filter: str | None = None):
    """Scan shop websites and analyze every Pokemon product for deals."""
    init_shop_db()

    logger.info("=" * 60)
    logger.info("SHOP DEAL ANALYZER — Finding underpriced cards")
    logger.info("=" * 60)

    # Scrape all shops
    all_products = scrape_all()

    if shop_filter:
        all_products = [
            p for p in all_products
            if shop_filter.lower() in (p.get("location") or "").lower()
            or shop_filter.lower() in (p.get("title") or "").lower()
        ]

    logger.info("Found %d products to analyze", len(all_products))

    scored = 0
    good_deals = 0

    for i, product in enumerate(all_products, 1):
        title = product.get("title", "Unknown")[:60]
        logger.info("[%d/%d] Analyzing: %s", i, len(all_products), title)

        try:
            analysis = score_shop_product(product)
        except Exception as e:
            logger.error("  Error scoring: %s", e)
            continue

        if not analysis:
            logger.warning("  Failed to get analysis")
            continue

        # Skip non-Pokemon products
        if not analysis.get("is_pokemon_cards", False):
            logger.info("  Skipped — not Pokemon cards")
            continue

        url = product.get("url", "")
        save_shop_deal(url, product, analysis)
        scored += 1

        pct = analysis.get("percent_of_market", 100)
        deal_score = analysis.get("deal_score", 0)
        strategy = analysis.get("profit_potential", {}).get("best_strategy", "")

        if analysis.get("is_good_deal"):
            good_deals += 1
            logger.info("  DEAL FOUND! %d%% of market | Score: %d | Strategy: %s",
                        pct, deal_score, strategy)
        else:
            logger.info("  %d%% of market | Score: %d | %s", pct, deal_score, strategy)

        # Small delay between API calls
        time.sleep(0.5)

    logger.info("=" * 60)
    logger.info("Analysis complete: %d products scored, %d good deals found", scored, good_deals)

    # Export
    filepath = export_shop_deals()
    if filepath:
        logger.info("Spreadsheet: %s", filepath)
    else:
        logger.info("No deals to export")

    return filepath


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Analyze card shop inventory for deals")
    parser.add_argument("--shop", type=str, default=None, help="Filter to specific shop name")
    parser.add_argument("--export-only", action="store_true", help="Just export existing data")
    args = parser.parse_args()

    if args.export_only:
        init_shop_db()
        path = export_shop_deals()
        if path:
            print(f"Exported to: {path}")
        else:
            print("No deals to export")
    else:
        path = analyze_shops(shop_filter=args.shop)
        if path:
            print(f"\nDone! Open your deals spreadsheet: {path}")
