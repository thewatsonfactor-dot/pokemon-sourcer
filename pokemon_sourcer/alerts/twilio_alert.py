"""Twilio SMS alert module.

Fires when a listing scores >= 85 (CONTACT NOW).
All credentials are read from environment variables — never hardcoded.
"""

import logging
import os

logger = logging.getLogger(__name__)

SMS_SCORE_THRESHOLD = 85


def send_sms_alert(listing: dict, score_data: dict) -> bool:
    """Send an SMS alert for a high-scoring listing.

    Returns True on success, False on any failure.
    """
    # Lazy import so the rest of the pipeline works even without twilio installed
    try:
        from twilio.rest import Client as TwilioClient
    except ImportError:
        logger.error("twilio package not installed. Run: pip install twilio")
        return False

    account_sid = os.environ.get("TWILIO_ACCOUNT_SID", "")
    auth_token = os.environ.get("TWILIO_AUTH_TOKEN", "")
    from_number = os.environ.get("TWILIO_FROM_NUMBER", "")
    to_number = os.environ.get("TWILIO_TO_NUMBER", "")

    if not all([account_sid, auth_token, from_number, to_number]):
        logger.error(
            "Twilio credentials incomplete. Check TWILIO_ACCOUNT_SID, "
            "TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER, TWILIO_TO_NUMBER in .env"
        )
        return False

    platform = listing.get("platform", "craigslist").upper()
    title = (listing.get("title") or "Unknown title")[:70]
    price = listing.get("price") or "N/A"
    score = score_data.get("total_score", 0)
    action = score_data.get("recommended_action", "CONTACT NOW")
    url = listing.get("url", "")
    is_urgent = listing.get("is_urgent", False)

    if is_urgent:
        body = (
            f"*** URGENT AUCTION — ENDING SOON ***\n"
            f"Platform : {platform}\n"
            f"Title    : {title}\n"
            f"Price    : {price}\n"
            f"Score    : {score}/100\n"
            f"Action   : BID NOW!\n"
            f"{url}"
        )
    else:
        body = (
            f"[{action}] Pokemon Card Alert\n"
            f"Platform : {platform}\n"
            f"Title    : {title}\n"
            f"Price    : {price}\n"
            f"Score    : {score}/100\n"
            f"{url}"
        )

    try:
        client = TwilioClient(account_sid, auth_token)
        msg = client.messages.create(body=body, from_=from_number, to=to_number)
        logger.info("SMS sent (SID: %s) for: %s", msg.sid, title)
        return True
    except Exception as e:
        logger.error("Twilio send failed: %s", e)
        return False
