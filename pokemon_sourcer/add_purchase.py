"""CLI tool for entering single card purchases.

Usage:
    python add_purchase.py                  # Interactive mode — prompts for each field
    python add_purchase.py --quick          # Quick mode — only required fields
    python add_purchase.py --photo card.jpg # Snap a pic — AI fills in the details
    python add_purchase.py --sold 5         # Mark purchase #5 as sold
    python add_purchase.py --list           # Show all unsold single purchases
    python add_purchase.py --list --sold    # Show sold purchases
    python add_purchase.py --pnl            # Show P&L summary
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)

import anthropic

from db.database import (
    add_single_purchase,
    get_purchase_summary,
    get_single_purchases,
    init_db,
    mark_single_sold,
)

MODEL = "claude-sonnet-4-20250514"


def _identify_card(image_path: str) -> dict | None:
    """Send a card photo to Claude Vision and get back card details."""
    path = Path(image_path).expanduser().resolve()
    if not path.exists():
        print(f"  File not found: {path}")
        return None

    # Read and encode the image
    suffix = path.suffix.lower()
    media_types = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".heic": "image/heic",
    }
    media_type = media_types.get(suffix, "image/jpeg")

    with open(path, "rb") as f:
        image_data = base64.standard_b64encode(f.read()).decode("utf-8")

    client = anthropic.Anthropic()

    print("  Analyzing card image with AI...")
    print()

    response = client.messages.create(
        model=MODEL,
        max_tokens=1024,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": image_data,
                        },
                    },
                    {
                        "type": "text",
                        "text": (
                            "You are a Pokemon card expert. Identify this card from the photo.\n\n"
                            "Return ONLY a JSON object with these fields:\n"
                            "{\n"
                            '  "card_name": "Full card name (e.g. Charizard Holo)",\n'
                            '  "card_set": "Set name (e.g. Base Set, Jungle, Neo Genesis, Skyridge)",\n'
                            '  "card_year": "Year of release (e.g. 1999)",\n'
                            '  "condition": "Estimated condition from photo: NM, LP, MP, HP, or DMG",\n'
                            '  "card_number": "Card number if visible (e.g. 4/102)",\n'
                            '  "is_first_edition": true/false,\n'
                            '  "is_shadowless": true/false,\n'
                            '  "is_holo": true/false,\n'
                            '  "language": "English, Japanese, etc.",\n'
                            '  "estimated_market_value": "$X - $Y range based on condition",\n'
                            '  "notes": "Any special details — stamped, promo, error, etc."\n'
                            "}\n\n"
                            "Be precise about the set — look at the set symbol, copyright year, "
                            "card number format, and any edition stamps. "
                            "If you can't identify something, use null for that field."
                        ),
                    },
                ],
            }
        ],
    )

    # Parse the JSON from Claude's response
    text = response.content[0].text
    # Find JSON in the response
    try:
        # Try to find JSON block
        if "```" in text:
            json_str = text.split("```")[1]
            if json_str.startswith("json"):
                json_str = json_str[4:]
            result = json.loads(json_str.strip())
        else:
            result = json.loads(text.strip())
    except (json.JSONDecodeError, IndexError):
        # Try to find anything between { and }
        start = text.find("{")
        end = text.rfind("}") + 1
        if start >= 0 and end > start:
            try:
                result = json.loads(text[start:end])
            except json.JSONDecodeError:
                print("  Could not parse AI response. Falling back to manual entry.")
                return None
        else:
            print("  Could not parse AI response. Falling back to manual entry.")
            return None

    return result


def photo_add(image_path: str) -> None:
    """Identify a card from photo, confirm details, and save purchase."""
    result = _identify_card(image_path)
    if result is None:
        print("  Falling back to manual entry...\n")
        interactive_add()
        return

    # Build card name with special flags
    card_name = result.get("card_name", "Unknown Card")
    extras = []
    if result.get("is_first_edition"):
        extras.append("1st Edition")
    if result.get("is_shadowless"):
        extras.append("Shadowless")
    if extras:
        card_name = f"{card_name} ({', '.join(extras)})"

    print("=" * 55)
    print("  AI CARD IDENTIFICATION")
    print("=" * 55)
    print(f"  Card:      {card_name}")
    if result.get("card_set"):
        print(f"  Set:       {result['card_set']}")
    if result.get("card_year"):
        print(f"  Year:      {result['card_year']}")
    if result.get("card_number"):
        print(f"  Number:    {result['card_number']}")
    if result.get("condition"):
        print(f"  Condition: {result['condition']}")
    if result.get("language") and result["language"] != "English":
        print(f"  Language:  {result['language']}")
    if result.get("estimated_market_value"):
        print(f"  Market:    {result['estimated_market_value']}")
    if result.get("notes"):
        print(f"  Notes:     {result['notes']}")
    print("-" * 55)
    print()

    # Let user confirm or edit
    confirm = input("  Does this look right? (Y/n): ").strip().lower()
    if confirm in ("n", "no"):
        print("  OK, let's fix it manually.\n")
        interactive_add()
        return

    # Ask for purchase price (AI can't know this)
    purchase_price = _prompt_float("What did you pay? ($)", required=True)

    # Ask for source
    print()
    print("  Source options: Card Shop / Card Show / Private Seller / Online / Other")
    source = _prompt("Source", default="Other")
    seller_name = _prompt("Seller name (optional)")
    city = _prompt("City (optional)", default="San Antonio")

    # Build notes from AI details
    ai_notes = []
    if result.get("card_number"):
        ai_notes.append(f"#{result['card_number']}")
    if result.get("estimated_market_value"):
        ai_notes.append(f"Market: {result['estimated_market_value']}")
    if result.get("notes"):
        ai_notes.append(result["notes"])
    if result.get("language") and result["language"] != "English":
        ai_notes.append(f"Language: {result['language']}")
    notes_str = " | ".join(ai_notes) if ai_notes else ""

    data = {
        "card_name": card_name,
        "card_set": result.get("card_set"),
        "card_year": str(result.get("card_year", "")) if result.get("card_year") else None,
        "condition": result.get("condition"),
        "purchase_price": purchase_price,
        "source": source,
        "seller_name": seller_name,
        "purchase_date": date.today().isoformat(),
        "city": city,
        "notes": notes_str,
    }

    # Final confirm
    print()
    print("-" * 55)
    print(f"  Card:   {data['card_name']}")
    print(f"  Set:    {data.get('card_set', '')}")
    print(f"  Price:  ${data['purchase_price']:.2f}")
    print(f"  Cond:   {data.get('condition', '')}")
    print(f"  Source: {data.get('source', '')}")
    print("-" * 55)

    save = input("  Save this purchase? (Y/n): ").strip().lower()
    if save in ("n", "no"):
        print("  Cancelled.")
        return

    row_id = add_single_purchase(data)
    print(f"\n  Saved! Purchase ID: {row_id}")
    print(f"  To mark as sold later: python add_purchase.py --sold {row_id}")
    print()


def _prompt(label: str, required: bool = False, default: str = "") -> str:
    """Prompt user for a value. Shows default if set."""
    suffix = f" [{default}]" if default else ""
    suffix += " *" if required else ""
    while True:
        val = input(f"  {label}{suffix}: ").strip()
        if not val and default:
            return default
        if not val and required:
            print(f"    ^ {label} is required.")
            continue
        return val


def _prompt_float(label: str, required: bool = False) -> float | None:
    """Prompt for a number."""
    while True:
        val = _prompt(label, required=required)
        if not val:
            return None
        try:
            return float(val.replace("$", "").replace(",", ""))
        except ValueError:
            print("    ^ Enter a number (e.g. 12.50)")


def interactive_add(quick: bool = False) -> None:
    """Walk user through entering a single card purchase."""
    print()
    print("=" * 50)
    print("  ADD SINGLE CARD PURCHASE")
    print("=" * 50)
    print("  Fields marked * are required.")
    print()

    data = {}

    data["card_name"] = _prompt("Card name (e.g. Charizard Base Set Holo)", required=True)
    data["purchase_price"] = _prompt_float("Purchase price ($)", required=True)

    if not quick:
        data["card_set"] = _prompt("Set (e.g. Base Set, Jungle, Neo Genesis)")
        data["card_year"] = _prompt("Year (e.g. 1999)")
        data["condition"] = _prompt("Condition (e.g. NM, LP, MP, HP, DMG)")

        print()
        print("  Source options: Card Shop / Card Show / Private Seller / Online / Other")
        data["source"] = _prompt("Source", default="Other")

        data["seller_name"] = _prompt("Seller name")
        data["purchase_date"] = _prompt("Purchase date (YYYY-MM-DD)", default=date.today().isoformat())
        data["city"] = _prompt("City (e.g. San Antonio)")
        data["notes"] = _prompt("Notes")
    else:
        data["source"] = "Other"
        data["purchase_date"] = date.today().isoformat()

    # Confirm
    print()
    print("-" * 50)
    print(f"  Card:   {data['card_name']}")
    print(f"  Price:  ${data['purchase_price']:.2f}")
    if data.get("card_set"):
        print(f"  Set:    {data['card_set']}")
    if data.get("condition"):
        print(f"  Cond:   {data['condition']}")
    if data.get("source") and data["source"] != "Other":
        print(f"  Source: {data['source']}")
    print("-" * 50)

    confirm = input("  Save this purchase? (Y/n): ").strip().lower()
    if confirm in ("n", "no"):
        print("  Cancelled.")
        return

    row_id = add_single_purchase(data)
    print(f"\n  Saved! Purchase ID: {row_id}")
    print(f"  To mark as sold later: python add_purchase.py --sold {row_id}")
    print()


def mark_sold(purchase_id: int) -> None:
    """Mark a single purchase as sold."""
    print()
    print(f"  MARK PURCHASE #{purchase_id} AS SOLD")
    print("-" * 40)

    sale_price = _prompt_float("Sale price ($)", required=True)
    sale_date = _prompt("Sale date (YYYY-MM-DD)", default=date.today().isoformat())
    sale_platform = _prompt("Sale platform (e.g. eBay, TCGPlayer, Local)")

    mark_single_sold(purchase_id, sale_price, sale_date, sale_platform)
    profit = sale_price - 0  # We don't have purchase price here easily
    print(f"\n  Marked purchase #{purchase_id} as sold for ${sale_price:.2f}")
    print()


def show_list(sold: bool = False) -> None:
    """Display single purchases."""
    if sold:
        purchases = get_single_purchases(sold_only=True)
        label = "SOLD"
    else:
        purchases = get_single_purchases(unsold_only=True)
        label = "UNSOLD (IN INVENTORY)"

    print()
    print(f"  SINGLE CARD PURCHASES — {label}")
    print("=" * 80)

    if not purchases:
        print("  No purchases found.")
        print()
        return

    total_cost = 0
    total_revenue = 0

    for p in purchases:
        pid = p["id"]
        name = p["card_name"][:40]
        price = p["purchase_price"]
        total_cost += price
        cond = p.get("condition") or ""
        source = p.get("source") or ""
        pdate = (p.get("purchase_date") or "")[:10]

        line = f"  #{pid:<4} ${price:>8.2f}  {name:<42} {cond:<5} {source:<15} {pdate}"

        if sold and p.get("sale_price"):
            sp = p["sale_price"]
            total_revenue += sp
            profit = sp - price
            sign = "+" if profit >= 0 else ""
            line += f"  -> ${sp:.2f} ({sign}${profit:.2f})"

        print(line)

    print("-" * 80)
    print(f"  Total cost: ${total_cost:.2f}  |  {len(purchases)} cards")
    if sold:
        net = total_revenue - total_cost
        sign = "+" if net >= 0 else ""
        print(f"  Total revenue: ${total_revenue:.2f}  |  Net P&L: {sign}${net:.2f}")
    print()


def show_pnl() -> None:
    """Display P&L summary."""
    summary = get_purchase_summary()
    sp = summary["single"]
    lp = summary["lots"]

    print()
    print("=" * 60)
    print("  PROFIT & LOSS SUMMARY")
    print("=" * 60)

    # Singles
    print()
    print("  SINGLE CARD PURCHASES:")
    print(f"    Cards bought:   {sp['total_cards']}")
    print(f"    Total cost:     ${sp['total_cost']:.2f}")
    print(f"    Cards sold:     {sp['cards_sold']}")
    if sp["cards_sold"]:
        print(f"    Revenue:        ${sp['total_revenue']:.2f}")
        net = sp["total_revenue"] - sp["sold_cost"]
        sign = "+" if net >= 0 else ""
        print(f"    Net P&L (sold): {sign}${net:.2f}")
        unsold_cost = sp["total_cost"] - sp["sold_cost"]
        print(f"    Unsold value:   ${unsold_cost:.2f} (at cost)")

    # Lots
    print()
    print("  LOT / BULK PURCHASES:")
    print(f"    Lots bought:    {lp['total_lots']}")
    print(f"    Total cards:    {lp['total_cards']}")
    print(f"    Total cost:     ${lp['total_cost']:.2f}")
    print(f"    Lots sold:      {lp['lots_sold']}")
    if lp["lots_sold"]:
        print(f"    Revenue:        ${lp['total_revenue']:.2f}")
        net = lp["total_revenue"] - lp["sold_cost"]
        sign = "+" if net >= 0 else ""
        print(f"    Net P&L (sold): {sign}${net:.2f}")

    # Combined
    print()
    total_cost = sp["total_cost"] + lp["total_cost"]
    total_rev = sp["total_revenue"] + lp["total_revenue"]
    total_sold_cost = sp["sold_cost"] + lp["sold_cost"]
    total_net = total_rev - total_sold_cost
    sign = "+" if total_net >= 0 else ""
    print(f"  COMBINED TOTALS:")
    print(f"    Total invested: ${total_cost:.2f}")
    print(f"    Total revenue:  ${total_rev:.2f}")
    print(f"    Net P&L:        {sign}${total_net:.2f}")

    # By source
    if summary["by_source"]:
        print()
        print("  BY SOURCE (Singles):")
        print(f"    {'Source':<20} {'Count':>6} {'Cost':>10} {'Sold':>5} {'Revenue':>10} {'P&L':>10}")
        print("    " + "-" * 63)
        for s in summary["by_source"]:
            net = s["revenue"] - s["sold_cost"]
            sign = "+" if net >= 0 else ""
            print(
                f"    {s['source']:<20} {s['count']:>6} "
                f"${s['total_cost']:>9.2f} {s['sold']:>5} "
                f"${s['revenue']:>9.2f} {sign}${net:>8.2f}"
            )

    print()
    print("=" * 60)
    print()


def main() -> None:
    parser = argparse.ArgumentParser(description="Single Card Purchase Tracker")
    parser.add_argument("--photo", "-i", type=str, metavar="IMAGE",
                        help="Snap a pic of a card — AI identifies it automatically")
    parser.add_argument("--quick", "-q", action="store_true",
                        help="Quick entry — only card name and price")
    parser.add_argument("--sold", "-s", type=int, metavar="ID",
                        help="Mark a purchase as sold (by ID)")
    parser.add_argument("--list", "-l", action="store_true",
                        help="List purchases (unsold by default)")
    parser.add_argument("--all", "-a", action="store_true",
                        help="Show all purchases (with --list)")
    parser.add_argument("--show-sold", action="store_true",
                        help="Show sold purchases (with --list)")
    parser.add_argument("--pnl", "-p", action="store_true",
                        help="Show P&L summary")
    args = parser.parse_args()

    init_db()

    if args.photo:
        photo_add(args.photo)
    elif args.sold:
        mark_sold(args.sold)
    elif args.list:
        if args.all:
            # Show all
            print()
            show_list(sold=False)
            show_list(sold=True)
        elif args.show_sold:
            show_list(sold=True)
        else:
            show_list(sold=False)
    elif args.pnl:
        show_pnl()
    else:
        interactive_add(quick=args.quick)


if __name__ == "__main__":
    main()
