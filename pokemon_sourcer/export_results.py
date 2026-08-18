"""Export pipeline results to Excel spreadsheet.

Generates a formatted .xlsx file with all listings, color-coded by score.
Run standalone or called automatically after each pipeline run.

Usage:
    python export_results.py              # export all results
    python export_results.py --today      # only today's results
    python export_results.py --score 70   # only score >= 70
"""

from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from db.database import get_purchase_summary, get_single_purchases

DB_PATH = Path(__file__).parent / "pokemon_sourcer.db"
EXPORT_DIR = Path(__file__).parent / "exports"


def _get_listings(min_score: int | None = None, today_only: bool = False) -> list[dict]:
    """Query listings from SQLite."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    conditions = []
    params = []

    # Only include actual Pokémon card listings (not plushies, games, etc.)
    conditions.append("is_pokemon_cards = 1")

    if min_score is not None:
        conditions.append("total_score >= ?")
        params.append(min_score)

    if today_only:
        conditions.append("date(created_at) = date('now')")

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    rows = conn.execute(
        f"""
        SELECT
            id, platform, title, price, location, total_score,
            recommended_action, reason, estimated_value_range,
            url, posted_date, sms_sent, created_at, description
        FROM listings
        {where}
        ORDER BY
            CASE WHEN total_score IS NULL THEN 0 ELSE total_score END DESC,
            created_at DESC
        """,
        params,
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _score_fill(score: int | None) -> PatternFill:
    """Return a cell fill color based on score."""
    if score is None:
        return PatternFill()
    if score >= 85:
        return PatternFill(start_color="22C55E", end_color="22C55E", fill_type="solid")  # green
    if score >= 70:
        return PatternFill(start_color="F59E0B", end_color="F59E0B", fill_type="solid")  # amber
    if score >= 50:
        return PatternFill(start_color="FDE68A", end_color="FDE68A", fill_type="solid")  # light yellow
    return PatternFill()


def _action_fill(action: str | None) -> PatternFill:
    """Return a cell fill for action column."""
    if action == "CONTACT NOW":
        return PatternFill(start_color="22C55E", end_color="22C55E", fill_type="solid")
    if action == "MONITOR":
        return PatternFill(start_color="F59E0B", end_color="F59E0B", fill_type="solid")
    return PatternFill()


def export_to_excel(
    min_score: int | None = None,
    today_only: bool = False,
    output_path: str | None = None,
) -> str:
    """Export listings to a formatted Excel file. Returns the file path."""
    listings = _get_listings(min_score=min_score, today_only=today_only)

    EXPORT_DIR.mkdir(exist_ok=True)
    if output_path:
        filepath = Path(output_path)
    else:
        timestamp = datetime.now().strftime("%Y-%m-%d_%H%M")
        suffix = ""
        if today_only:
            suffix += "_today"
        if min_score:
            suffix += f"_score{min_score}+"
        filepath = EXPORT_DIR / f"pokemon_results_{timestamp}{suffix}.xlsx"

    wb = Workbook()

    # ── Sheet 1: All Results ──────────────────────────────────────────
    ws = wb.active
    ws.title = "All Results"

    columns = [
        ("Score", 8),
        ("Action", 16),
        ("Platform", 14),
        ("Title", 50),
        ("Price", 12),
        ("Est. Value", 16),
        ("Location", 20),
        ("Reason", 55),
        ("URL", 50),
        ("Posted", 14),
        ("SMS Sent", 10),
        ("Scraped At", 18),
    ]

    # Header row
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
    thin_border = Border(
        left=Side(style="thin"),
        right=Side(style="thin"),
        top=Side(style="thin"),
        bottom=Side(style="thin"),
    )

    for col_idx, (name, width) in enumerate(columns, 1):
        cell = ws.cell(row=1, column=col_idx, value=name)
        cell.font = header_font
        cell.fill = header_fill
        cell.border = thin_border
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    # Data rows
    for row_idx, listing in enumerate(listings, 2):
        score = listing.get("total_score")
        action = listing.get("recommended_action", "")

        row_data = [
            score if score is not None else "",
            action,
            (listing.get("platform") or "").upper(),
            listing.get("title", ""),
            listing.get("price", ""),
            listing.get("estimated_value_range", ""),
            listing.get("location", ""),
            listing.get("reason", ""),
            listing.get("url", ""),
            listing.get("posted_date", ""),
            "Yes" if listing.get("sms_sent") else "",
            listing.get("created_at", ""),
        ]

        for col_idx, value in enumerate(row_data, 1):
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.border = thin_border
            cell.alignment = Alignment(vertical="top", wrap_text=True)

        # Color the score cell
        ws.cell(row=row_idx, column=1).fill = _score_fill(score)
        ws.cell(row=row_idx, column=1).font = Font(bold=True, size=12)
        ws.cell(row=row_idx, column=1).alignment = Alignment(horizontal="center")

        # Color the action cell
        ws.cell(row=row_idx, column=2).fill = _action_fill(action)
        ws.cell(row=row_idx, column=2).font = Font(bold=True)

        # Make URL a hyperlink
        url_cell = ws.cell(row=row_idx, column=9)
        if url_cell.value:
            url_cell.hyperlink = str(url_cell.value)
            url_cell.font = Font(color="0563C1", underline="single")

    # Freeze header row
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    # ── Sheet 2: Summary Stats ────────────────────────────────────────
    ws2 = wb.create_sheet("Summary")

    ws2["A1"] = "Pokemon Card Sourcing Pipeline — Summary"
    ws2["A1"].font = Font(bold=True, size=14)

    ws2["A3"] = "Generated:"
    ws2["B3"] = datetime.now().strftime("%Y-%m-%d %H:%M")

    ws2["A4"] = "Total Listings:"
    ws2["B4"] = len(listings)

    # Count by action
    contact_now = sum(1 for l in listings if l.get("recommended_action") == "CONTACT NOW")
    monitor = sum(1 for l in listings if l.get("recommended_action") == "MONITOR")
    skip = sum(1 for l in listings if l.get("recommended_action") == "SKIP")
    unscored = sum(1 for l in listings if l.get("total_score") is None)

    ws2["A6"] = "CONTACT NOW (85+):"
    ws2["B6"] = contact_now
    ws2["B6"].fill = PatternFill(start_color="22C55E", end_color="22C55E", fill_type="solid")

    ws2["A7"] = "MONITOR (70-84):"
    ws2["B7"] = monitor
    ws2["B7"].fill = PatternFill(start_color="F59E0B", end_color="F59E0B", fill_type="solid")

    ws2["A8"] = "SKIP (<70):"
    ws2["B8"] = skip

    ws2["A9"] = "Unscored:"
    ws2["B9"] = unscored

    # Count by platform
    ws2["A11"] = "By Platform:"
    ws2["A11"].font = Font(bold=True)
    platforms = {}
    for l in listings:
        p = (l.get("platform") or "unknown").upper()
        platforms[p] = platforms.get(p, 0) + 1

    for i, (platform, count) in enumerate(sorted(platforms.items(), key=lambda x: -x[1])):
        ws2.cell(row=12 + i, column=1, value=platform)
        ws2.cell(row=12 + i, column=2, value=count)

    ws2.column_dimensions["A"].width = 25
    ws2.column_dimensions["B"].width = 15

    # ── Sheet 3: Single Card Purchases ────────────────────────────────────
    try:
        all_singles = get_single_purchases()
    except Exception:
        all_singles = []

    if all_singles:
        ws3 = wb.create_sheet("Single Purchases")

        sp_columns = [
            ("ID", 6),
            ("Card Name", 40),
            ("Set", 20),
            ("Year", 8),
            ("Condition", 10),
            ("Purchase $", 12),
            ("Source", 16),
            ("Seller", 18),
            ("Date", 12),
            ("City", 16),
            ("Sold?", 8),
            ("Sale $", 12),
            ("Sale Date", 12),
            ("Platform", 12),
            ("Profit", 12),
            ("Notes", 30),
        ]

        for col_idx, (name, width) in enumerate(sp_columns, 1):
            cell = ws3.cell(row=1, column=col_idx, value=name)
            cell.font = header_font
            cell.fill = header_fill
            cell.border = thin_border
            cell.alignment = Alignment(horizontal="center", vertical="center")
            ws3.column_dimensions[get_column_letter(col_idx)].width = width

        profit_green = PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid")
        profit_red = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")

        for row_idx, p in enumerate(all_singles, 2):
            sold = bool(p.get("sold"))
            profit = None
            if sold and p.get("sale_price") is not None:
                profit = p["sale_price"] - p["purchase_price"]

            row_data = [
                p["id"],
                p.get("card_name", ""),
                p.get("card_set", ""),
                p.get("card_year", ""),
                p.get("condition", ""),
                p.get("purchase_price"),
                p.get("source", ""),
                p.get("seller_name", ""),
                (p.get("purchase_date") or "")[:10],
                p.get("city", ""),
                "Yes" if sold else "No",
                p.get("sale_price") if sold else "",
                (p.get("sale_date") or "")[:10] if sold else "",
                p.get("sale_platform", "") if sold else "",
                profit if profit is not None else "",
                p.get("notes", ""),
            ]

            for col_idx, value in enumerate(row_data, 1):
                cell = ws3.cell(row=row_idx, column=col_idx, value=value)
                cell.border = thin_border
                cell.alignment = Alignment(vertical="top", wrap_text=True)

            # Color profit column
            if profit is not None:
                profit_cell = ws3.cell(row=row_idx, column=15)
                profit_cell.fill = profit_green if profit >= 0 else profit_red
                profit_cell.font = Font(bold=True)

            # Format price columns as currency
            for c in (6, 12, 15):
                cell = ws3.cell(row=row_idx, column=c)
                if isinstance(cell.value, (int, float)):
                    cell.number_format = '$#,##0.00'

        ws3.freeze_panes = "A2"
        ws3.auto_filter.ref = ws3.dimensions

    # ── Sheet 4: P&L Summary ─────────────────────────────────────────────
    try:
        summary = get_purchase_summary()
    except Exception:
        summary = None

    if summary:
        ws4 = wb.create_sheet("P&L Summary")
        bold = Font(bold=True, size=11)
        title_font = Font(bold=True, size=14)

        ws4["A1"] = "Profit & Loss Summary"
        ws4["A1"].font = title_font
        ws4["A3"] = "Generated:"
        ws4["B3"] = datetime.now().strftime("%Y-%m-%d %H:%M")

        # Single purchases section
        sp = summary["single"]
        ws4["A5"] = "SINGLE CARD PURCHASES"
        ws4["A5"].font = Font(bold=True, size=12)
        ws4["A5"].fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
        ws4["B5"].fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")

        labels_sp = [
            ("Cards bought", sp["total_cards"]),
            ("Total cost", sp["total_cost"]),
            ("Cards sold", sp["cards_sold"]),
            ("Revenue", sp["total_revenue"]),
            ("Cost of sold cards", sp["sold_cost"]),
            ("Net P&L (sold)", sp["total_revenue"] - sp["sold_cost"]),
            ("Unsold inventory (at cost)", sp["total_cost"] - sp["sold_cost"]),
        ]
        for i, (label, val) in enumerate(labels_sp):
            ws4.cell(row=6 + i, column=1, value=label).font = bold
            cell = ws4.cell(row=6 + i, column=2, value=val)
            if isinstance(val, float):
                cell.number_format = '$#,##0.00'

        # Lot purchases section
        lp = summary["lots"]
        row_start = 14
        ws4.cell(row=row_start, column=1, value="LOT / BULK PURCHASES").font = Font(bold=True, size=12)
        ws4.cell(row=row_start, column=1).fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
        ws4.cell(row=row_start, column=2).fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")

        labels_lp = [
            ("Lots bought", lp["total_lots"]),
            ("Total cards", lp["total_cards"]),
            ("Total cost", lp["total_cost"]),
            ("Lots sold", lp["lots_sold"]),
            ("Revenue", lp["total_revenue"]),
            ("Cost of sold lots", lp["sold_cost"]),
            ("Net P&L (sold)", lp["total_revenue"] - lp["sold_cost"]),
        ]
        for i, (label, val) in enumerate(labels_lp):
            ws4.cell(row=row_start + 1 + i, column=1, value=label).font = bold
            cell = ws4.cell(row=row_start + 1 + i, column=2, value=val)
            if isinstance(val, float):
                cell.number_format = '$#,##0.00'

        # Combined totals
        row_combined = 23
        ws4.cell(row=row_combined, column=1, value="COMBINED TOTALS").font = Font(bold=True, size=12)
        ws4.cell(row=row_combined, column=1).fill = PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid")
        ws4.cell(row=row_combined, column=2).fill = PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid")

        total_invested = sp["total_cost"] + lp["total_cost"]
        total_rev = sp["total_revenue"] + lp["total_revenue"]
        total_sold_cost = sp["sold_cost"] + lp["sold_cost"]
        total_net = total_rev - total_sold_cost

        combined = [
            ("Total invested", total_invested),
            ("Total revenue", total_rev),
            ("Net P&L", total_net),
        ]
        for i, (label, val) in enumerate(combined):
            ws4.cell(row=row_combined + 1 + i, column=1, value=label).font = bold
            cell = ws4.cell(row=row_combined + 1 + i, column=2, value=val)
            if isinstance(val, float):
                cell.number_format = '$#,##0.00'
            if label == "Net P&L":
                cell.font = Font(bold=True, size=13)
                cell.fill = PatternFill(
                    start_color="C6EFCE" if val >= 0 else "FFC7CE",
                    end_color="C6EFCE" if val >= 0 else "FFC7CE",
                    fill_type="solid",
                )

        # By source breakdown
        if summary["by_source"]:
            row_src = 28
            ws4.cell(row=row_src, column=1, value="BY SOURCE (Singles)").font = Font(bold=True, size=12)
            ws4.cell(row=row_src, column=1).fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")

            src_headers = ["Source", "Cards", "Cost", "Sold", "Revenue", "P&L"]
            for ci, h in enumerate(src_headers, 1):
                cell = ws4.cell(row=row_src + 1, column=ci, value=h)
                cell.font = header_font
                cell.fill = header_fill

            for ri, s in enumerate(summary["by_source"]):
                r = row_src + 2 + ri
                ws4.cell(row=r, column=1, value=s["source"])
                ws4.cell(row=r, column=2, value=s["count"])
                ws4.cell(row=r, column=3, value=s["total_cost"]).number_format = '$#,##0.00'
                ws4.cell(row=r, column=4, value=s["sold"])
                ws4.cell(row=r, column=5, value=s["revenue"]).number_format = '$#,##0.00'
                net = s["revenue"] - s["sold_cost"]
                pnl_cell = ws4.cell(row=r, column=6, value=net)
                pnl_cell.number_format = '$#,##0.00'
                pnl_cell.fill = PatternFill(
                    start_color="C6EFCE" if net >= 0 else "FFC7CE",
                    end_color="C6EFCE" if net >= 0 else "FFC7CE",
                    fill_type="solid",
                )

        ws4.column_dimensions["A"].width = 28
        ws4.column_dimensions["B"].width = 16
        for c in "CDEF":
            ws4.column_dimensions[c].width = 14

    # Save
    wb.save(str(filepath))
    return str(filepath)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Export pipeline results to Excel")
    parser.add_argument("--today", action="store_true", help="Only today's results")
    parser.add_argument("--score", type=int, default=None, help="Minimum score filter")
    parser.add_argument("--output", type=str, default=None, help="Output file path")
    args = parser.parse_args()

    path = export_to_excel(
        min_score=args.score,
        today_only=args.today,
        output_path=args.output,
    )
    print(f"Exported to: {path}")
