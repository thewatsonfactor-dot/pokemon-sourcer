# Pokémon Card AI Sourcing Pipeline — Sprint 1

Automated pipeline that scrapes Craigslist for Pokémon card listings across
four Texas cities, scores each with Claude, and fires an SMS alert for anything
that looks like a deal.

## Architecture

```
┌─────────────┐   raw listings   ┌──────────────┐   score dict   ┌─────────────┐
│  Craigslist │ ──────────────→  │ Claude Scorer│ ─────────────→ │ Twilio SMS  │
│   Scraper   │                  │  (0–100)     │                │  (score≥85) │
└─────────────┘                  └──────────────┘                └─────────────┘
       │                                │
       └──────────────┬─────────────────┘
                      ↓
               SQLite Database
            (deduplication + storage)
```

### What runs every 30 minutes

1. **Scrape** — Austin, San Antonio, Houston, Dallas × 8 search terms
2. **Deduplicate** — skip any URL already in the DB
3. **Enrich** — fetch detail page for each new listing (description, exact price, date)
4. **Persist** — save all new listings before scoring (prevents double-processing on crash)
5. **Score** — Claude evaluates each listing on 5 dimensions → 0–100 total
6. **Alert** — SMS sent for any listing scoring ≥ 85

---

## Project Layout

```
pokemon_sourcer/
├── main.py                   # Entry point + 30-min cron loop
├── .env                      # Your credentials (never commit)
├── .env.example              # Template
├── requirements.txt
├── pokemon_sourcer.db        # SQLite DB (auto-created on first run)
│
├── db/
│   └── database.py           # Schema, insert, update, dedup helpers
│
├── scraper/
│   └── craigslist.py         # Scraper — 4 cities × 8 terms
│
├── scorer/
│   └── claude_scorer.py      # Claude API integration
│
└── alerts/
    └── twilio_alert.py       # Twilio SMS dispatch
```

---

## Setup

### 1. Install dependencies

```bash
cd pokemon_sourcer
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Create your `.env`

```bash
cp .env.example .env
```

Edit `.env`:

```
ANTHROPIC_API_KEY=sk-ant-...

TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_AUTH_TOKEN=your_auth_token_here
TWILIO_FROM_NUMBER=+1XXXXXXXXXX    # your Twilio number
TWILIO_TO_NUMBER=+1XXXXXXXXXX      # your personal number
```

**Getting API keys:**

| Service | Where |
|---------|-------|
| Anthropic | [console.anthropic.com](https://console.anthropic.com) → API Keys |
| Twilio Account SID + Auth Token | [console.twilio.com](https://console.twilio.com) → Dashboard |
| Twilio phone number | Console → Phone Numbers → Buy a Number (~$1/mo) |

### 3. Run

```bash
python main.py
```

Runs immediately, then every 30 minutes. Keep alive with:

```bash
nohup python main.py > pipeline.log 2>&1 &
```

---

## Scoring System (Two-Track)

The scorer uses **two tracks** and picks whichever produces the higher score:

### Track A: Vintage / WOTC (1999–2003)

| Dimension | Weight | Signal |
|-----------|--------|--------|
| Pokémon Relevance | 25 % | Definitely Pokémon cards, not merch/plushies |
| Vintage Likelihood | 30 % | WOTC sets, 1st Edition, Shadowless, Neo-era |
| Bulk / Volume | 15 % | 100+ cards, binders, full collections |
| Price-to-Value Ratio | 20 % | Listed price vs. market comps |
| Seller Urgency | 10 % | Moving sale, estate, "must sell fast" |

**Vintage bonuses:** 1st Edition (+25), Shadowless (+20), WOTC set name (+15), 1999–2003 era (+10)

### Track B: Bulk / Modern Arbitrage

| Card Count | Price/Card | Base Score |
|------------|-----------|------------|
| 100+ cards | < $0.10 | 75 |
| 500+ cards | < $0.07 | 80 |
| 1000+ cards | < $0.05 | 85 |

**Bonus:** "some holos/rares" mentioned = +10 on top

### Actions

| Score | Action | Alert |
|-------|--------|-------|
| ≥ 85 | **CONTACT NOW** | SMS sent immediately |
| 70–84 | **MONITOR** | Saved to DB, no SMS |
| < 70 | **SKIP** | Saved to DB, no SMS |

### Value References

| Card Type | Market Value |
|-----------|-------------|
| 1st Edition holos | $50–$5,000+ per card |
| Shadowless holos | $30–$2,000+ per card |
| Unlimited WOTC holos | $10–$500 per card |
| Modern bulk | $0.03–$0.10 per card |

---

## Database

Schema lives in `db/database.py`. The DB file is created automatically.

Useful queries:

```bash
# All high-scoring listings
sqlite3 pokemon_sourcer.db \
  "SELECT title, price, total_score, recommended_action, reason
   FROM listings
   WHERE total_score >= 70
   ORDER BY total_score DESC;"

# Today's SMS alerts
sqlite3 pokemon_sourcer.db \
  "SELECT title, price, total_score, url
   FROM listings
   WHERE sms_sent = 1 AND date(created_at) = date('now');"

# Full run stats
sqlite3 pokemon_sourcer.db \
  "SELECT
     COUNT(*) total,
     SUM(CASE WHEN total_score IS NOT NULL THEN 1 ELSE 0 END) scored,
     SUM(sms_sent) alerted,
     AVG(total_score) avg_score
   FROM listings;"
```

---

## Adding More Platforms (Sprint 2+)

The pipeline is designed to be extended. To add Facebook Marketplace, OfferUp,
or any other source:

1. Create `scraper/facebook.py` (or any name) that exports `scrape_all()`:

```python
def scrape_all() -> list[dict]:
    """Return a list of listing dicts with these keys:
        url (str, unique)    platform (str)
        title (str)          description (str | None)
        price (str | None)   location (str | None)
        posted_date (str | None)
    """
    ...
```

2. Call it inside `main.py` alongside the Craigslist scraper:

```python
from scraper.craigslist import scrape_all as cl_scrape
from scraper.facebook   import scrape_all as fb_scrape

raw_listings = cl_scrape() + fb_scrape()
```

The deduplication, scoring, and alerting steps are platform-agnostic.

---

## Cost Estimate

| Item | Unit Cost | Per 100 new listings |
|------|-----------|----------------------|
| Claude Sonnet 4 scoring | ~$0.003 / listing | ~$0.30 |
| Twilio SMS | $0.0075 / SMS | $0.08 (≈10 alerts) |
| Craigslist scraping | Free | — |

**Typical daily cost:** < $1 for active Texas markets.

---

## Notes

- The scraper respects Craigslist with 2.5–6 s random delays between requests.
- Each listing URL is stored in SQLite as a unique key — the same listing is
  never scored or alerted on twice across runs.
- All credentials are environment-variable only; `.env` is git-ignored.
