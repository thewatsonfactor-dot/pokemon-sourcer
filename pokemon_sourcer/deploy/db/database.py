"""SQLite persistence layer.

Schema keeps all raw listing data plus scored fields so the DB is the single
source of truth for every listing the pipeline has ever seen.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).parent.parent / "pokemon_sourcer.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    url                  TEXT    UNIQUE NOT NULL,
    platform             TEXT    NOT NULL DEFAULT 'craigslist',
    title                TEXT,
    description          TEXT,
    price                TEXT,
    location             TEXT,
    posted_date          TEXT,
    scraped_at           TEXT    NOT NULL,
    -- Scoring fields (NULL until scored)
    is_pokemon_cards     INTEGER,
    total_score          INTEGER,
    scores_json          TEXT,
    reason               TEXT,
    estimated_value_range TEXT,
    recommended_action   TEXT,
    is_urgent            INTEGER NOT NULL DEFAULT 0,
    listing_type         TEXT,
    sms_sent             INTEGER NOT NULL DEFAULT 0,
    created_at           TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_listings_url    ON listings(url);
CREATE INDEX IF NOT EXISTS idx_listings_score  ON listings(total_score);
CREATE INDEX IF NOT EXISTS idx_listings_action ON listings(recommended_action);

-- ── Single card purchases (individual buys, not bulk lots) ──────────────
CREATE TABLE IF NOT EXISTS single_purchases (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    card_name        TEXT    NOT NULL,
    card_set         TEXT,
    card_year        TEXT,
    condition        TEXT,
    purchase_price   REAL    NOT NULL,
    source           TEXT    NOT NULL DEFAULT 'Other',
    seller_name      TEXT,
    purchase_date    TEXT,
    city             TEXT,
    notes            TEXT,
    -- Sale tracking (filled in when card is sold)
    sold             INTEGER NOT NULL DEFAULT 0,
    sale_price       REAL,
    sale_date        TEXT,
    sale_platform    TEXT,
    created_at       TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_sp_source ON single_purchases(source);
CREATE INDEX IF NOT EXISTS idx_sp_sold   ON single_purchases(sold);

-- ── Lot purchases (bulk buys from scraped listings) ─────────────────────
CREATE TABLE IF NOT EXISTS lot_purchases (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    listing_id       INTEGER,
    description      TEXT,
    total_cards      INTEGER,
    purchase_price   REAL    NOT NULL,
    source           TEXT,
    seller_name      TEXT,
    purchase_date    TEXT,
    city             TEXT,
    notes            TEXT,
    -- Sale tracking
    sold             INTEGER NOT NULL DEFAULT 0,
    sale_price       REAL,
    sale_date        TEXT,
    sale_platform    TEXT,
    created_at       TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (listing_id) REFERENCES listings(id)
);
"""


@contextmanager
def _db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with _db() as conn:
        conn.executescript(_SCHEMA)
    logger.info("Database ready at %s", DB_PATH)


def is_duplicate(url: str) -> bool:
    with _db() as conn:
        row = conn.execute(
            "SELECT 1 FROM listings WHERE url = ?", (url,)
        ).fetchone()
    return row is not None


def save_listing(listing: dict) -> None:
    """Insert a new listing. Silently skips if URL already exists."""
    with _db() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO listings
                (url, platform, title, description, price, location, posted_date, scraped_at, is_urgent, listing_type)
            VALUES
                (:url, :platform, :title, :description, :price, :location, :posted_date, :scraped_at, :is_urgent, :listing_type)
            """,
            {
                "url": listing["url"],
                "platform": listing.get("platform", "craigslist"),
                "title": listing.get("title"),
                "description": listing.get("description"),
                "price": listing.get("price"),
                "location": listing.get("location"),
                "posted_date": listing.get("posted_date"),
                "scraped_at": datetime.now(timezone.utc).isoformat(),
                "is_urgent": 1 if listing.get("is_urgent") else 0,
                "listing_type": listing.get("listing_type"),
            },
        )


def update_score(url: str, score_data: dict) -> None:
    with _db() as conn:
        conn.execute(
            """
            UPDATE listings
            SET
                is_pokemon_cards      = :is_pokemon_cards,
                total_score           = :total_score,
                scores_json           = :scores_json,
                reason                = :reason,
                estimated_value_range = :estimated_value_range,
                recommended_action    = :recommended_action
            WHERE url = :url
            """,
            {
                "url": url,
                "is_pokemon_cards": 1 if score_data.get("is_pokemon_cards", True) else 0,
                "total_score": score_data["total_score"],
                "scores_json": json.dumps(score_data.get("scores", {})),
                "reason": score_data.get("reason"),
                "estimated_value_range": score_data.get("estimated_value_range"),
                "recommended_action": score_data.get("recommended_action"),
            },
        )


def mark_sms_sent(url: str) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE listings SET sms_sent = 1 WHERE url = ?", (url,)
        )


# ── Single Purchase helpers ───────────────────────────────────────────────


def add_single_purchase(data: dict) -> int:
    """Insert a single card purchase. Returns the new row ID."""
    with _db() as conn:
        cur = conn.execute(
            """
            INSERT INTO single_purchases
                (card_name, card_set, card_year, condition,
                 purchase_price, source, seller_name, purchase_date,
                 city, notes)
            VALUES
                (:card_name, :card_set, :card_year, :condition,
                 :purchase_price, :source, :seller_name, :purchase_date,
                 :city, :notes)
            """,
            {
                "card_name": data["card_name"],
                "card_set": data.get("card_set"),
                "card_year": data.get("card_year"),
                "condition": data.get("condition"),
                "purchase_price": data["purchase_price"],
                "source": data.get("source", "Other"),
                "seller_name": data.get("seller_name"),
                "purchase_date": data.get("purchase_date"),
                "city": data.get("city"),
                "notes": data.get("notes"),
            },
        )
    return cur.lastrowid


def mark_single_sold(purchase_id: int, sale_price: float,
                     sale_date: str, sale_platform: str = "") -> None:
    """Mark a single purchase as sold."""
    with _db() as conn:
        conn.execute(
            """
            UPDATE single_purchases
            SET sold = 1, sale_price = ?, sale_date = ?, sale_platform = ?
            WHERE id = ?
            """,
            (sale_price, sale_date, sale_platform, purchase_id),
        )


def get_single_purchases(sold_only: bool = False,
                         unsold_only: bool = False) -> list[dict]:
    """Get single card purchases with optional sold/unsold filter."""
    query = "SELECT * FROM single_purchases"
    if sold_only:
        query += " WHERE sold = 1"
    elif unsold_only:
        query += " WHERE sold = 0"
    query += " ORDER BY created_at DESC"

    with _db() as conn:
        rows = conn.execute(query).fetchall()
    return [dict(r) for r in rows]


def get_purchase_summary() -> dict:
    """Get P&L summary for single vs lot purchases."""
    with _db() as conn:
        # Single purchases
        sp = conn.execute("""
            SELECT
                COUNT(*)                              AS total_cards,
                COALESCE(SUM(purchase_price), 0)      AS total_cost,
                COUNT(CASE WHEN sold = 1 THEN 1 END) AS cards_sold,
                COALESCE(SUM(CASE WHEN sold = 1 THEN sale_price END), 0)    AS total_revenue,
                COALESCE(SUM(CASE WHEN sold = 1 THEN purchase_price END), 0) AS sold_cost
            FROM single_purchases
        """).fetchone()

        # Lot purchases
        lp = conn.execute("""
            SELECT
                COUNT(*)                              AS total_lots,
                COALESCE(SUM(total_cards), 0)         AS total_cards,
                COALESCE(SUM(purchase_price), 0)      AS total_cost,
                COUNT(CASE WHEN sold = 1 THEN 1 END) AS lots_sold,
                COALESCE(SUM(CASE WHEN sold = 1 THEN sale_price END), 0)    AS total_revenue,
                COALESCE(SUM(CASE WHEN sold = 1 THEN purchase_price END), 0) AS sold_cost
            FROM lot_purchases
        """).fetchone()

        # By source breakdown for singles
        sources = conn.execute("""
            SELECT
                source,
                COUNT(*)                              AS count,
                COALESCE(SUM(purchase_price), 0)      AS total_cost,
                COUNT(CASE WHEN sold = 1 THEN 1 END) AS sold,
                COALESCE(SUM(CASE WHEN sold = 1 THEN sale_price END), 0) AS revenue,
                COALESCE(SUM(CASE WHEN sold = 1 THEN purchase_price END), 0) AS sold_cost
            FROM single_purchases
            GROUP BY source
            ORDER BY total_cost DESC
        """).fetchall()

    return {
        "single": dict(sp),
        "lots": dict(lp),
        "by_source": [dict(r) for r in sources],
    }


def get_top_listings(min_score: int = 70, limit: int = 50) -> list[dict]:
    with _db() as conn:
        rows = conn.execute(
            """
            SELECT * FROM listings
            WHERE total_score >= ?
            ORDER BY total_score DESC, created_at DESC
            LIMIT ?
            """,
            (min_score, limit),
        ).fetchall()
    return [dict(r) for r in rows]
