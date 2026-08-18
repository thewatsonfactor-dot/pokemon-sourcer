"""Web app for Pokemon card purchase tracking.

Share the link with Evan — works on any phone or computer.

Usage:
    python web.py                  # Start on your local network
    python web.py --public         # Use ngrok to get a public URL (for anywhere access)

Then open the URL on any phone/computer.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import tempfile
from datetime import date, datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)

import anthropic
from flask import Flask, jsonify, redirect, render_template_string, request, url_for

from db.database import (
    add_single_purchase,
    get_purchase_summary,
    get_single_purchases,
    init_db,
    mark_single_sold,
)

app = Flask(__name__)
app.secret_key = os.urandom(24)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MODEL = "claude-sonnet-4-20250514"

# ── Card identification via Claude Vision ────────────────────────────────────

def identify_card(image_bytes: bytes, media_type: str) -> dict | None:
    """Send card photo to Claude Vision, return structured card data."""
    image_data = base64.standard_b64encode(image_bytes).decode("utf-8")
    client = anthropic.Anthropic()

    try:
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
                                "You are a Pokemon card expert. Identify this card.\n\n"
                                "Return ONLY a JSON object:\n"
                                "{\n"
                                '  "card_name": "Full name (e.g. Charizard Holo)",\n'
                                '  "card_set": "Set name (e.g. Base Set, Jungle)",\n'
                                '  "card_year": "Release year (e.g. 1999)",\n'
                                '  "condition": "Condition estimate: NM, LP, MP, HP, or DMG",\n'
                                '  "card_number": "Card number if visible (e.g. 4/102)",\n'
                                '  "is_first_edition": true/false,\n'
                                '  "is_shadowless": true/false,\n'
                                '  "is_holo": true/false,\n'
                                '  "language": "English, Japanese, etc.",\n'
                                '  "estimated_market_value": "$X - $Y range",\n'
                                '  "notes": "Special details — stamped, promo, error, etc."\n'
                                "}\n\n"
                                "Be precise about the set — check the set symbol, copyright, "
                                "card number format, edition stamps. Use null if unsure."
                            ),
                        },
                    ],
                }
            ],
        )

        text = response.content[0].text
        # Parse JSON
        if "```" in text:
            json_str = text.split("```")[1]
            if json_str.startswith("json"):
                json_str = json_str[4:]
            return json.loads(json_str.strip())
        else:
            start = text.find("{")
            end = text.rfind("}") + 1
            if start >= 0 and end > start:
                return json.loads(text[start:end])
    except Exception as e:
        logger.error("Card identification failed: %s", e)

    return None


# ── HTML Templates ───────────────────────────────────────────────────────────

BASE_CSS = """
<style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
        font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
        background: #0f172a; color: #e2e8f0;
        min-height: 100vh;
    }
    .container { max-width: 600px; margin: 0 auto; padding: 16px; }
    h1 { font-size: 1.5rem; text-align: center; padding: 16px 0; color: #fbbf24; }
    h2 { font-size: 1.2rem; color: #fbbf24; margin: 16px 0 8px; }
    .card {
        background: #1e293b; border-radius: 12px; padding: 20px;
        margin-bottom: 16px; box-shadow: 0 4px 6px rgba(0,0,0,0.3);
    }
    .nav {
        display: flex; gap: 8px; justify-content: center;
        padding: 12px 0; flex-wrap: wrap;
    }
    .nav a {
        background: #334155; color: #e2e8f0; text-decoration: none;
        padding: 10px 18px; border-radius: 8px; font-size: 0.9rem;
        font-weight: 600;
    }
    .nav a.active, .nav a:hover { background: #fbbf24; color: #0f172a; }
    .btn {
        background: #fbbf24; color: #0f172a; border: none;
        padding: 14px 24px; border-radius: 8px; font-size: 1rem;
        font-weight: 700; cursor: pointer; width: 100%;
        margin-top: 12px;
    }
    .btn:hover { background: #f59e0b; }
    .btn-secondary { background: #334155; color: #e2e8f0; }
    .btn-danger { background: #ef4444; color: white; }
    .btn-success { background: #22c55e; color: white; }
    input, select, textarea {
        width: 100%; padding: 12px; border-radius: 8px;
        border: 2px solid #334155; background: #0f172a;
        color: #e2e8f0; font-size: 1rem; margin-top: 4px;
    }
    input:focus, select:focus { border-color: #fbbf24; outline: none; }
    label { display: block; margin-top: 12px; font-weight: 600; color: #94a3b8; font-size: 0.9rem; }
    .field-row { margin-bottom: 4px; }
    .ai-result {
        background: #1a2332; border: 2px solid #fbbf24;
        border-radius: 12px; padding: 16px; margin: 12px 0;
    }
    .ai-result .label { color: #94a3b8; font-size: 0.8rem; }
    .ai-result .value { color: #e2e8f0; font-size: 1.1rem; font-weight: 600; }
    .market-value { color: #22c55e; font-size: 1.2rem; font-weight: 700; }
    .upload-area {
        border: 3px dashed #334155; border-radius: 12px;
        padding: 40px 20px; text-align: center; cursor: pointer;
        transition: border-color 0.3s;
    }
    .upload-area:hover { border-color: #fbbf24; }
    .upload-area .icon { font-size: 3rem; margin-bottom: 8px; }
    .upload-area p { color: #94a3b8; }
    .purchase-item {
        background: #1e293b; border-radius: 8px; padding: 12px;
        margin-bottom: 8px; display: flex; justify-content: space-between;
        align-items: center;
    }
    .purchase-item .name { font-weight: 600; }
    .purchase-item .details { color: #94a3b8; font-size: 0.85rem; }
    .purchase-item .price { color: #fbbf24; font-weight: 700; font-size: 1.1rem; }
    .stat-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
    .stat-box {
        background: #1e293b; border-radius: 8px; padding: 16px; text-align: center;
    }
    .stat-box .number { font-size: 1.8rem; font-weight: 700; color: #fbbf24; }
    .stat-box .label { color: #94a3b8; font-size: 0.8rem; margin-top: 4px; }
    .profit { color: #22c55e; }
    .loss { color: #ef4444; }
    .badge {
        display: inline-block; padding: 2px 8px; border-radius: 4px;
        font-size: 0.75rem; font-weight: 700;
    }
    .badge-sold { background: #22c55e; color: white; }
    .badge-inv { background: #3b82f6; color: white; }
    .spinner {
        display: none; text-align: center; padding: 40px;
    }
    .spinner.active { display: block; }
    .spinner .dots { font-size: 2rem; animation: pulse 1.5s infinite; }
    @keyframes pulse { 0%,100% { opacity: 0.3; } 50% { opacity: 1; } }
    .hidden { display: none; }
    img.preview { max-width: 100%; border-radius: 8px; margin: 12px 0; }
</style>
"""

NAV_HTML = """
<div class="nav">
    <a href="/" class="{home_active}">Scan Card</a>
    <a href="/add" class="{add_active}">Manual Add</a>
    <a href="/inventory" class="{inv_active}">Inventory</a>
    <a href="/pnl" class="{pnl_active}">P&L</a>
</div>
"""


def nav(active: str = "") -> str:
    return NAV_HTML.format(
        home_active="active" if active == "home" else "",
        add_active="active" if active == "add" else "",
        inv_active="active" if active == "inventory" else "",
        pnl_active="active" if active == "pnl" else "",
    )


HOME_PAGE = """
<!DOCTYPE html>
<html><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pokemon Card Scanner</title>
""" + BASE_CSS + """
</head><body>
<div class="container">
    <h1>Pokemon Card Scanner</h1>
    """ + NAV_HTML + """

    <form method="POST" action="/scan" enctype="multipart/form-data" id="scanForm">
        <input type="hidden" name="mode" id="scanMode" value="lookup">
        <div class="card">
            <div class="upload-area" onclick="document.getElementById('photo').click()">
                <div class="icon">📸</div>
                <p><b>Tap to take a photo</b></p>
                <p>or choose from gallery</p>
            </div>
            <input type="file" id="photo" name="photo" accept="image/*" capture="environment"
                   style="display:none" onchange="showPreview(this)">
            <img id="preview" class="preview hidden">

            <div id="modeButtons" class="hidden" style="margin-top: 16px;">
                <button type="button" class="btn" onclick="submitScan('lookup')"
                    style="background: #3b82f6; margin-bottom: 8px;">
                    🔍 Just Check Value
                </button>
                <button type="button" class="btn" onclick="submitScan('purchase')">
                    💰 I'm Buying This
                </button>
            </div>
        </div>

        <div id="spinner" class="spinner">
            <div class="dots">🔍</div>
            <p style="color: #fbbf24; margin-top: 12px; font-weight: 600;">
                AI is identifying your card...
            </p>
        </div>
    </form>

    {% if error %}
    <div class="card" style="border: 2px solid #ef4444;">
        <p style="color: #ef4444;">{{ error }}</p>
    </div>
    {% endif %}
</div>

<script>
function showPreview(input) {
    if (input.files && input.files[0]) {
        var reader = new FileReader();
        reader.onload = function(e) {
            var img = document.getElementById('preview');
            img.src = e.target.result;
            img.classList.remove('hidden');
            document.querySelector('.upload-area').style.display = 'none';
            document.getElementById('modeButtons').classList.remove('hidden');
        }
        reader.readAsDataURL(input.files[0]);
    }
}
function submitScan(mode) {
    document.getElementById('scanMode').value = mode;
    document.getElementById('modeButtons').classList.add('hidden');
    document.getElementById('spinner').classList.add('active');
    document.getElementById('scanForm').submit();
}
</script>
</body></html>
"""

RESULT_PAGE = """
<!DOCTYPE html>
<html><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Card Identified!</title>
""" + BASE_CSS + """
</head><body>
<div class="container">
    <h1>Card Identified!</h1>
    """ + NAV_HTML + """

    <div class="ai-result">
        <div class="field-row"><span class="label">Card</span><br>
            <span class="value">{{ card_name }}</span></div>
        {% if card_set %}
        <div class="field-row"><span class="label">Set</span><br>
            <span class="value">{{ card_set }}</span></div>
        {% endif %}
        {% if card_year %}
        <div class="field-row"><span class="label">Year</span><br>
            <span class="value">{{ card_year }}</span></div>
        {% endif %}
        {% if condition %}
        <div class="field-row"><span class="label">Condition</span><br>
            <span class="value">{{ condition }}</span></div>
        {% endif %}
        {% if estimated_market_value %}
        <div class="field-row"><span class="label">Market Value</span><br>
            <span class="market-value">{{ estimated_market_value }}</span></div>
        {% endif %}
        {% if notes %}
        <div class="field-row"><span class="label">Notes</span><br>
            <span class="value" style="font-size:0.9rem;">{{ notes }}</span></div>
        {% endif %}
    </div>

    <form method="POST" action="/save">
        <input type="hidden" name="card_name" value="{{ card_name }}">
        <input type="hidden" name="card_set" value="{{ card_set or '' }}">
        <input type="hidden" name="card_year" value="{{ card_year or '' }}">
        <input type="hidden" name="condition" value="{{ condition or '' }}">
        <input type="hidden" name="card_number" value="{{ card_number or '' }}">
        <input type="hidden" name="market_value" value="{{ estimated_market_value or '' }}">
        <input type="hidden" name="ai_notes" value="{{ notes or '' }}">
        <input type="hidden" name="language" value="{{ language or '' }}">

        <div class="card">
            <label>Purchase Price ($) *</label>
            <input type="number" name="purchase_price" step="0.01" min="0"
                   required placeholder="What did you pay?" inputmode="decimal"
                   style="font-size: 1.3rem; font-weight: 700;">

            <label>Source</label>
            <select name="source">
                <option value="Card Shop">Card Shop</option>
                <option value="Card Show">Card Show</option>
                <option value="Private Seller">Private Seller</option>
                <option value="Online">Online</option>
                <option value="Other" selected>Other</option>
            </select>

            <label>Seller Name</label>
            <input type="text" name="seller_name" placeholder="Optional">

            <label>City</label>
            <input type="text" name="city" value="San Antonio" placeholder="City">

            <button type="submit" class="btn">Save Purchase</button>
        </div>
    </form>

    <a href="/" class="btn btn-secondary" style="display:block; text-align:center; text-decoration:none; margin-top:8px;">
        Scan Another Card
    </a>
</div>
</body></html>
"""

SAVED_PAGE = """
<!DOCTYPE html>
<html><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Saved!</title>
""" + BASE_CSS + """
</head><body>
<div class="container">
    <h1>Saved!</h1>
    """ + NAV_HTML + """

    <div class="card" style="text-align: center;">
        <div style="font-size: 3rem; margin-bottom: 12px;">✅</div>
        <p style="font-size: 1.2rem; font-weight: 700;">{{ card_name }}</p>
        <p style="color: #fbbf24; font-size: 1.5rem; font-weight: 700; margin: 8px 0;">
            ${{ "%.2f"|format(price) }}
        </p>
        <p style="color: #94a3b8;">Purchase #{{ purchase_id }}</p>
    </div>

    <a href="/" class="btn" style="display:block; text-align:center; text-decoration:none;">
        Scan Another Card
    </a>
    <a href="/inventory" class="btn btn-secondary" style="display:block; text-align:center; text-decoration:none; margin-top:8px;">
        View Inventory
    </a>
</div>
</body></html>
"""

LOOKUP_PAGE = """
<!DOCTYPE html>
<html><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Card Value</title>
""" + BASE_CSS + """
<style>
    .value-hero {
        text-align: center; padding: 20px;
        background: linear-gradient(135deg, #1a2332, #1e3a5f);
        border: 2px solid #fbbf24; border-radius: 12px; margin: 12px 0;
    }
    .value-hero .card-title { font-size: 1.3rem; font-weight: 700; margin-bottom: 4px; }
    .value-hero .set-info { color: #94a3b8; margin-bottom: 12px; }
    .value-hero .big-value { font-size: 2rem; font-weight: 700; color: #22c55e; }
    .value-hero .condition-tag {
        display: inline-block; background: #334155; padding: 4px 12px;
        border-radius: 16px; font-size: 0.85rem; margin-top: 8px; color: #fbbf24;
    }
    .detail-row {
        display: flex; justify-content: space-between; padding: 10px 0;
        border-bottom: 1px solid #334155;
    }
    .detail-row .label { color: #94a3b8; }
    .detail-row .value { font-weight: 600; }
</style>
</head><body>
<div class="container">
    <h1>Card Value Lookup</h1>
    """ + NAV_HTML + """

    <div class="value-hero">
        <div class="card-title">{{ card_name }}</div>
        <div class="set-info">
            {{ card_set or '' }}{% if card_year %} · {{ card_year }}{% endif %}
            {% if card_number %} · #{{ card_number }}{% endif %}
        </div>
        {% if estimated_market_value %}
        <div class="big-value">{{ estimated_market_value }}</div>
        {% endif %}
        {% if condition %}
        <div class="condition-tag">Condition: {{ condition }}</div>
        {% endif %}
    </div>

    <div class="card">
        {% if notes %}
        <div class="detail-row">
            <span class="label">Details</span>
            <span class="value" style="text-align:right; max-width:60%;">{{ notes }}</span>
        </div>
        {% endif %}
        {% if language and language != 'English' %}
        <div class="detail-row">
            <span class="label">Language</span>
            <span class="value">{{ language }}</span>
        </div>
        {% endif %}
        {% if is_holo %}
        <div class="detail-row">
            <span class="label">Holo</span>
            <span class="value" style="color:#fbbf24;">Yes</span>
        </div>
        {% endif %}
        {% if is_first_edition %}
        <div class="detail-row">
            <span class="label">1st Edition</span>
            <span class="value" style="color:#22c55e;">Yes</span>
        </div>
        {% endif %}
    </div>

    <form method="POST" action="/save-from-lookup">
        <input type="hidden" name="card_name" value="{{ card_name }}">
        <input type="hidden" name="card_set" value="{{ card_set or '' }}">
        <input type="hidden" name="card_year" value="{{ card_year or '' }}">
        <input type="hidden" name="condition" value="{{ condition or '' }}">
        <input type="hidden" name="card_number" value="{{ card_number or '' }}">
        <input type="hidden" name="market_value" value="{{ estimated_market_value or '' }}">
        <input type="hidden" name="ai_notes" value="{{ notes or '' }}">
        <input type="hidden" name="language" value="{{ language or '' }}">

        <button type="submit" class="btn" style="margin-top: 4px;">
            💰 I Want to Buy This — Log Purchase
        </button>
    </form>

    <a href="/" class="btn btn-secondary" style="display:block; text-align:center; text-decoration:none; margin-top:8px;">
        Scan Another Card
    </a>
</div>
</body></html>
"""

PURCHASE_FROM_LOOKUP_PAGE = """
<!DOCTYPE html>
<html><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Log Purchase</title>
""" + BASE_CSS + """
</head><body>
<div class="container">
    <h1>Log Purchase</h1>
    """ + NAV_HTML + """

    <div class="ai-result">
        <div class="field-row"><span class="label">Card</span><br>
            <span class="value">{{ card_name }}</span></div>
        {% if card_set %}
        <div class="field-row"><span class="label">Set</span><br>
            <span class="value">{{ card_set }}</span></div>
        {% endif %}
        {% if market_value %}
        <div class="field-row"><span class="label">Market Value</span><br>
            <span class="market-value">{{ market_value }}</span></div>
        {% endif %}
    </div>

    <form method="POST" action="/save">
        <input type="hidden" name="card_name" value="{{ card_name }}">
        <input type="hidden" name="card_set" value="{{ card_set or '' }}">
        <input type="hidden" name="card_year" value="{{ card_year or '' }}">
        <input type="hidden" name="condition" value="{{ condition or '' }}">
        <input type="hidden" name="card_number" value="{{ card_number or '' }}">
        <input type="hidden" name="market_value" value="{{ market_value or '' }}">
        <input type="hidden" name="ai_notes" value="{{ ai_notes or '' }}">
        <input type="hidden" name="language" value="{{ language or '' }}">

        <div class="card">
            <label>Purchase Price ($) *</label>
            <input type="number" name="purchase_price" step="0.01" min="0"
                   required placeholder="What did you pay?" inputmode="decimal"
                   style="font-size: 1.3rem; font-weight: 700;">

            <label>Source</label>
            <select name="source">
                <option value="Card Shop" selected>Card Shop</option>
                <option value="Card Show">Card Show</option>
                <option value="Private Seller">Private Seller</option>
                <option value="Online">Online</option>
                <option value="Other">Other</option>
            </select>

            <label>Seller Name</label>
            <input type="text" name="seller_name" placeholder="Optional">

            <label>City</label>
            <input type="text" name="city" value="San Antonio">

            <button type="submit" class="btn">Save Purchase</button>
        </div>
    </form>

    <a href="/" class="btn btn-secondary" style="display:block; text-align:center; text-decoration:none; margin-top:8px;">
        Cancel
    </a>
</div>
</body></html>
"""

MANUAL_ADD_PAGE = """
<!DOCTYPE html>
<html><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Add Card Manually</title>
""" + BASE_CSS + """
</head><body>
<div class="container">
    <h1>Add Card Manually</h1>
    """ + NAV_HTML + """

    <form method="POST" action="/save">
        <div class="card">
            <label>Card Name *</label>
            <input type="text" name="card_name" required placeholder="e.g. Charizard Holo">

            <label>Set</label>
            <input type="text" name="card_set" placeholder="e.g. Base Set">

            <label>Year</label>
            <input type="text" name="card_year" placeholder="e.g. 1999">

            <label>Condition</label>
            <select name="condition">
                <option value="">-- Select --</option>
                <option value="NM">NM (Near Mint)</option>
                <option value="LP">LP (Lightly Played)</option>
                <option value="MP">MP (Moderately Played)</option>
                <option value="HP">HP (Heavily Played)</option>
                <option value="DMG">DMG (Damaged)</option>
            </select>

            <label>Purchase Price ($) *</label>
            <input type="number" name="purchase_price" step="0.01" min="0"
                   required placeholder="0.00" inputmode="decimal"
                   style="font-size: 1.3rem; font-weight: 700;">

            <label>Source</label>
            <select name="source">
                <option value="Card Shop">Card Shop</option>
                <option value="Card Show">Card Show</option>
                <option value="Private Seller">Private Seller</option>
                <option value="Online">Online</option>
                <option value="Other" selected>Other</option>
            </select>

            <label>Seller Name</label>
            <input type="text" name="seller_name" placeholder="Optional">

            <label>City</label>
            <input type="text" name="city" value="San Antonio">

            <label>Notes</label>
            <textarea name="notes" rows="2" placeholder="Optional"></textarea>

            <input type="hidden" name="card_number" value="">
            <input type="hidden" name="market_value" value="">
            <input type="hidden" name="ai_notes" value="">
            <input type="hidden" name="language" value="">

            <button type="submit" class="btn">Save Purchase</button>
        </div>
    </form>
</div>
</body></html>
"""

INVENTORY_PAGE = """
<!DOCTYPE html>
<html><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Inventory</title>
""" + BASE_CSS + """
</head><body>
<div class="container">
    <h1>Card Inventory</h1>
    """ + NAV_HTML + """

    <div class="stat-grid">
        <div class="stat-box">
            <div class="number">{{ unsold|length }}</div>
            <div class="label">In Inventory</div>
        </div>
        <div class="stat-box">
            <div class="number">${{ "%.2f"|format(total_cost) }}</div>
            <div class="label">Total Invested</div>
        </div>
    </div>

    <h2>Unsold Cards</h2>
    {% if unsold %}
        {% for p in unsold %}
        <div class="purchase-item">
            <div>
                <div class="name">{{ p.card_name[:35] }}</div>
                <div class="details">
                    {{ p.card_set or '' }} {{ p.condition or '' }}
                    {% if p.source and p.source != 'Other' %} · {{ p.source }}{% endif %}
                    · {{ (p.purchase_date or '')[:10] }}
                </div>
            </div>
            <div style="text-align: right;">
                <div class="price">${{ "%.2f"|format(p.purchase_price) }}</div>
                <a href="/mark-sold/{{ p.id }}" style="color: #22c55e; font-size: 0.8rem;">Mark Sold</a>
            </div>
        </div>
        {% endfor %}
    {% else %}
        <div class="card" style="text-align:center; color:#94a3b8;">
            <p>No cards yet. <a href="/" style="color:#fbbf24;">Scan one!</a></p>
        </div>
    {% endif %}

    {% if sold %}
    <h2>Sold Cards</h2>
        {% for p in sold %}
        <div class="purchase-item">
            <div>
                <div class="name">{{ p.card_name[:35] }}</div>
                <div class="details">
                    Bought ${{ "%.2f"|format(p.purchase_price) }} · Sold ${{ "%.2f"|format(p.sale_price) }}
                    {% if p.sale_platform %} on {{ p.sale_platform }}{% endif %}
                </div>
            </div>
            <div style="text-align: right;">
                {% set profit = p.sale_price - p.purchase_price %}
                <div class="{{ 'profit' if profit >= 0 else 'loss' }}" style="font-weight:700; font-size:1.1rem;">
                    {{ '+' if profit >= 0 else '' }}${{ "%.2f"|format(profit) }}
                </div>
                <span class="badge badge-sold">SOLD</span>
            </div>
        </div>
        {% endfor %}
    {% endif %}
</div>
</body></html>
"""

MARK_SOLD_PAGE = """
<!DOCTYPE html>
<html><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mark Sold</title>
""" + BASE_CSS + """
</head><body>
<div class="container">
    <h1>Mark as Sold</h1>
    """ + NAV_HTML + """

    <div class="card">
        <p style="font-size: 1.1rem; font-weight: 700;">{{ purchase.card_name }}</p>
        <p style="color: #94a3b8;">Bought for ${{ "%.2f"|format(purchase.purchase_price) }}</p>
    </div>

    <form method="POST" action="/mark-sold/{{ purchase.id }}">
        <div class="card">
            <label>Sale Price ($) *</label>
            <input type="number" name="sale_price" step="0.01" min="0" required
                   inputmode="decimal" style="font-size: 1.3rem; font-weight: 700;">

            <label>Sale Platform</label>
            <select name="sale_platform">
                <option value="eBay">eBay</option>
                <option value="TCGPlayer">TCGPlayer</option>
                <option value="Mercari">Mercari</option>
                <option value="Local">Local / In Person</option>
                <option value="Other">Other</option>
            </select>

            <button type="submit" class="btn btn-success">Mark Sold</button>
        </div>
    </form>

    <a href="/inventory" class="btn btn-secondary" style="display:block; text-align:center; text-decoration:none;">
        Cancel
    </a>
</div>
</body></html>
"""

PNL_PAGE = """
<!DOCTYPE html>
<html><head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Profit & Loss</title>
""" + BASE_CSS + """
</head><body>
<div class="container">
    <h1>Profit & Loss</h1>
    """ + NAV_HTML + """

    {% set sp = summary.single %}
    {% set lp = summary.lots %}
    {% set total_invested = sp.total_cost + lp.total_cost %}
    {% set total_rev = sp.total_revenue + lp.total_revenue %}
    {% set total_net = total_rev - (sp.sold_cost + lp.sold_cost) %}

    <div class="stat-grid">
        <div class="stat-box">
            <div class="number">${{ "%.2f"|format(total_invested) }}</div>
            <div class="label">Total Invested</div>
        </div>
        <div class="stat-box">
            <div class="number {{ 'profit' if total_net >= 0 else 'loss' }}">
                {{ '+' if total_net >= 0 else '' }}${{ "%.2f"|format(total_net) }}
            </div>
            <div class="label">Net P&L</div>
        </div>
    </div>

    <div class="card">
        <h2>Single Cards</h2>
        <div style="display:flex; justify-content:space-between; margin:8px 0;">
            <span style="color:#94a3b8;">Cards bought</span>
            <span style="font-weight:700;">{{ sp.total_cards }}</span>
        </div>
        <div style="display:flex; justify-content:space-between; margin:8px 0;">
            <span style="color:#94a3b8;">Total cost</span>
            <span style="font-weight:700;">${{ "%.2f"|format(sp.total_cost) }}</span>
        </div>
        <div style="display:flex; justify-content:space-between; margin:8px 0;">
            <span style="color:#94a3b8;">Cards sold</span>
            <span style="font-weight:700;">{{ sp.cards_sold }}</span>
        </div>
        <div style="display:flex; justify-content:space-between; margin:8px 0;">
            <span style="color:#94a3b8;">Revenue</span>
            <span style="font-weight:700;">${{ "%.2f"|format(sp.total_revenue) }}</span>
        </div>
        {% set sp_net = sp.total_revenue - sp.sold_cost %}
        <div style="display:flex; justify-content:space-between; margin:8px 0; border-top:1px solid #334155; padding-top:8px;">
            <span style="font-weight:700;">Net P&L</span>
            <span class="{{ 'profit' if sp_net >= 0 else 'loss' }}" style="font-weight:700; font-size:1.1rem;">
                {{ '+' if sp_net >= 0 else '' }}${{ "%.2f"|format(sp_net) }}
            </span>
        </div>
    </div>

    <div class="card">
        <h2>Bulk Lots</h2>
        <div style="display:flex; justify-content:space-between; margin:8px 0;">
            <span style="color:#94a3b8;">Lots bought</span>
            <span style="font-weight:700;">{{ lp.total_lots }}</span>
        </div>
        <div style="display:flex; justify-content:space-between; margin:8px 0;">
            <span style="color:#94a3b8;">Total cost</span>
            <span style="font-weight:700;">${{ "%.2f"|format(lp.total_cost) }}</span>
        </div>
        <div style="display:flex; justify-content:space-between; margin:8px 0;">
            <span style="color:#94a3b8;">Lots sold</span>
            <span style="font-weight:700;">{{ lp.lots_sold }}</span>
        </div>
        {% set lp_net = lp.total_revenue - lp.sold_cost %}
        <div style="display:flex; justify-content:space-between; margin:8px 0; border-top:1px solid #334155; padding-top:8px;">
            <span style="font-weight:700;">Net P&L</span>
            <span class="{{ 'profit' if lp_net >= 0 else 'loss' }}" style="font-weight:700; font-size:1.1rem;">
                {{ '+' if lp_net >= 0 else '' }}${{ "%.2f"|format(lp_net) }}
            </span>
        </div>
    </div>

    {% if summary.by_source %}
    <div class="card">
        <h2>By Source</h2>
        {% for s in summary.by_source %}
        <div style="display:flex; justify-content:space-between; margin:8px 0; padding:8px 0; border-bottom:1px solid #334155;">
            <div>
                <div style="font-weight:700;">{{ s.source }}</div>
                <div style="color:#94a3b8; font-size:0.85rem;">{{ s.count }} cards · {{ s.sold }} sold</div>
            </div>
            <div style="text-align:right;">
                <div style="color:#94a3b8; font-size:0.85rem;">Cost: ${{ "%.2f"|format(s.total_cost) }}</div>
                {% set s_net = s.revenue - s.sold_cost %}
                <div class="{{ 'profit' if s_net >= 0 else 'loss' }}" style="font-weight:700;">
                    {{ '+' if s_net >= 0 else '' }}${{ "%.2f"|format(s_net) }}
                </div>
            </div>
        </div>
        {% endfor %}
    </div>
    {% endif %}
</div>
</body></html>
"""


# ── Routes ────────────────────────────────────────────────────────────────────

@app.route("/")
def home():
    return render_template_string(HOME_PAGE, home_active="active",
                                  add_active="", inv_active="", pnl_active="")


@app.route("/scan", methods=["POST"])
def scan():
    photo = request.files.get("photo")
    if not photo:
        return render_template_string(HOME_PAGE, error="No photo uploaded",
                                      home_active="active", add_active="",
                                      inv_active="", pnl_active="")

    mode = request.form.get("mode", "lookup")  # "lookup" or "purchase"

    # Determine media type
    filename = photo.filename or "photo.jpg"
    ext = Path(filename).suffix.lower()
    media_types = {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".gif": "image/gif",
        ".webp": "image/webp", ".heic": "image/jpeg",
    }
    media_type = media_types.get(ext, "image/jpeg")

    image_bytes = photo.read()
    result = identify_card(image_bytes, media_type)

    if result is None:
        return render_template_string(HOME_PAGE,
                                      error="Could not identify the card. Try a clearer photo or add manually.",
                                      home_active="active", add_active="",
                                      inv_active="", pnl_active="")

    # Build card name
    card_name = result.get("card_name", "Unknown Card")
    extras = []
    if result.get("is_first_edition"):
        extras.append("1st Edition")
    if result.get("is_shadowless"):
        extras.append("Shadowless")
    if extras:
        card_name = f"{card_name} ({', '.join(extras)})"

    template_data = dict(
        card_name=card_name,
        card_set=result.get("card_set"),
        card_year=result.get("card_year"),
        condition=result.get("condition"),
        card_number=result.get("card_number"),
        estimated_market_value=result.get("estimated_market_value"),
        notes=result.get("notes"),
        language=result.get("language"),
        is_holo=result.get("is_holo"),
        is_first_edition=result.get("is_first_edition"),
        home_active="active", add_active="",
        inv_active="", pnl_active="",
    )

    if mode == "lookup":
        # Value check only — big display of the card value
        return render_template_string(LOOKUP_PAGE, **template_data)
    else:
        # Purchase flow — go straight to price entry
        return render_template_string(RESULT_PAGE, **template_data)


@app.route("/save-from-lookup", methods=["POST"])
def save_from_lookup():
    """User checked value first, now wants to log the purchase."""
    return render_template_string(PURCHASE_FROM_LOOKUP_PAGE,
                                  card_name=request.form.get("card_name", ""),
                                  card_set=request.form.get("card_set", ""),
                                  card_year=request.form.get("card_year", ""),
                                  condition=request.form.get("condition", ""),
                                  card_number=request.form.get("card_number", ""),
                                  market_value=request.form.get("market_value", ""),
                                  ai_notes=request.form.get("ai_notes", ""),
                                  language=request.form.get("language", ""),
                                  home_active="", add_active="",
                                  inv_active="", pnl_active="")


@app.route("/add")
def manual_add():
    return render_template_string(MANUAL_ADD_PAGE,
                                  home_active="", add_active="active",
                                  inv_active="", pnl_active="")


@app.route("/save", methods=["POST"])
def save():
    card_name = request.form.get("card_name", "Unknown")
    purchase_price = float(request.form.get("purchase_price", 0))

    # Build notes
    ai_notes = []
    if request.form.get("card_number"):
        ai_notes.append(f"#{request.form['card_number']}")
    if request.form.get("market_value"):
        ai_notes.append(f"Market: {request.form['market_value']}")
    if request.form.get("ai_notes"):
        ai_notes.append(request.form["ai_notes"])
    if request.form.get("language") and request.form["language"] != "English":
        ai_notes.append(f"Language: {request.form['language']}")
    if request.form.get("notes"):
        ai_notes.append(request.form["notes"])
    notes_str = " | ".join(ai_notes) if ai_notes else ""

    data = {
        "card_name": card_name,
        "card_set": request.form.get("card_set") or None,
        "card_year": request.form.get("card_year") or None,
        "condition": request.form.get("condition") or None,
        "purchase_price": purchase_price,
        "source": request.form.get("source", "Other"),
        "seller_name": request.form.get("seller_name") or None,
        "purchase_date": date.today().isoformat(),
        "city": request.form.get("city") or None,
        "notes": notes_str or None,
    }

    row_id = add_single_purchase(data)

    return render_template_string(SAVED_PAGE,
                                  card_name=card_name,
                                  price=purchase_price,
                                  purchase_id=row_id,
                                  home_active="", add_active="",
                                  inv_active="", pnl_active="")


@app.route("/inventory")
def inventory():
    unsold = get_single_purchases(unsold_only=True)
    sold = get_single_purchases(sold_only=True)
    total_cost = sum(p["purchase_price"] for p in unsold)

    return render_template_string(INVENTORY_PAGE,
                                  unsold=unsold, sold=sold,
                                  total_cost=total_cost,
                                  home_active="", add_active="",
                                  inv_active="active", pnl_active="")


@app.route("/mark-sold/<int:purchase_id>", methods=["GET", "POST"])
def mark_sold_route(purchase_id: int):
    if request.method == "POST":
        sale_price = float(request.form.get("sale_price", 0))
        sale_platform = request.form.get("sale_platform", "")
        mark_single_sold(purchase_id, sale_price, date.today().isoformat(), sale_platform)
        return redirect(url_for("inventory"))

    # GET — show form
    all_purchases = get_single_purchases()
    purchase = None
    for p in all_purchases:
        if p["id"] == purchase_id:
            purchase = p
            break

    if not purchase:
        return redirect(url_for("inventory"))

    return render_template_string(MARK_SOLD_PAGE,
                                  purchase=purchase,
                                  home_active="", add_active="",
                                  inv_active="active", pnl_active="")


@app.route("/pnl")
def pnl():
    summary = get_purchase_summary()
    return render_template_string(PNL_PAGE,
                                  summary=summary,
                                  home_active="", add_active="",
                                  inv_active="", pnl_active="active")


# ── Main ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    import socket

    parser = argparse.ArgumentParser(description="Pokemon Card Scanner — Web App")
    parser.add_argument("--port", type=int, default=5555, help="Port number")
    parser.add_argument("--public", action="store_true",
                        help="Try to create a public URL with ngrok")
    args = parser.parse_args()

    init_db()

    # Get local IP for sharing on same WiFi
    hostname = socket.gethostname()
    try:
        local_ip = socket.gethostbyname(hostname)
    except Exception:
        local_ip = "127.0.0.1"

    print()
    print("=" * 55)
    print("  POKEMON CARD SCANNER — Web App")
    print("=" * 55)
    print()
    print(f"  Your computer:  http://localhost:{args.port}")
    print(f"  Same WiFi:      http://{local_ip}:{args.port}")
    print()
    print("  Share that second link with Evan!")
    print("  Works on any phone or computer on the same WiFi.")
    print()

    if args.public:
        try:
            from pyngrok import ngrok
            tunnel = ngrok.connect(args.port)
            print(f"  PUBLIC URL:     {tunnel.public_url}")
            print("  ^ Share this link — works from ANYWHERE")
            print()
        except ImportError:
            print("  For public URL: pip install pyngrok")
            print("  Then run: python web.py --public")
            print()

    print("  Ctrl+C to stop.")
    print("=" * 55)
    print()

    app.run(host="0.0.0.0", port=args.port, debug=False)
