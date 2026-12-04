"""Brevo transactional email delivery."""
import logging

import requests

from backend.config import settings

logger = logging.getLogger(__name__)

BREVO_URL = "https://api.brevo.com/v3/smtp/email"


def send_email_otp(email: str, otp: str) -> bool:
    """Send a login OTP. Return True only when Brevo accepts the request."""
    api_key = settings.BREVO_API_KEY.get_secret_value().strip()
    if not api_key:
        logger.error("OTP email delivery is unavailable: BREVO_API_KEY is not configured")
        return False

    sender_email = settings.BREVO_SENDER_EMAIL.strip()
    if not sender_email:
        logger.error("OTP email delivery is unavailable: sender email is not configured")
        return False

    headers = {
        "accept": "application/json",
        "api-key": api_key,
        "content-type": "application/json",
    }
    payload = {
        "sender": {"name": "RBI Ledger", "email": sender_email},
        "to": [{"email": email}],
        "subject": "RBI Ledger - Your Secure Login OTP",
        "htmlContent": (
            "<html><body>"
            "<h2>Secure Authentication Verification</h2>"
            f"<p>Your login OTP is <strong>{otp}</strong>.</p>"
            "<p>This code is valid for 5 minutes. Do not share it with anyone.</p>"
            "</body></html>"
        ),
    }

    try:
        response = requests.post(
            BREVO_URL,
            json=payload,
            headers=headers,
            timeout=(3.05, 10),
        )
    except requests.RequestException:
        # Do not log recipient, OTP, API key, request body, or provider response.
        logger.exception("OTP email delivery request failed")
        return False

    if response.status_code in (200, 201, 202):
        logger.info("Brevo accepted an OTP email request")
        return True

    logger.error("Brevo rejected OTP email delivery (HTTP %s)", response.status_code)
    return False
