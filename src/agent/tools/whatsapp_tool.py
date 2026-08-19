"""
Tool: notify_user
Sends a WhatsApp message to the user via Twilio's WhatsApp sandbox.
Replace with WhatsApp Business API when production credentials are available.
"""

import os
from twilio.rest import Client


def notify_user(user_id: str, message: str) -> dict:
    """
    Send a WhatsApp summary to the user.

    Args:
        user_id: Identifier for the user (currently mapped to a phone number
                 via USER_WHATSAPP_NUMBER env var; extend to a user lookup
                 when multi-user support is added).
        message: Plain-language outcome summary.

    Returns:
        {"sid": str, "status": str}
    """
    account_sid = os.environ["TWILIO_ACCOUNT_SID"]
    auth_token = os.environ["TWILIO_AUTH_TOKEN"]
    from_whatsapp = os.environ["TWILIO_WHATSAPP_FROM"]
    to_whatsapp = os.environ["USER_WHATSAPP_NUMBER"]

    client = Client(account_sid, auth_token)
    msg = client.messages.create(
        from_=from_whatsapp,
        to=to_whatsapp,
        body=_format_message(message),
    )

    return {"sid": msg.sid, "status": msg.status}


def _format_message(raw: str) -> str:
    prefix = "🤖 *Bill Whisperer*\n\n"
    return prefix + raw
