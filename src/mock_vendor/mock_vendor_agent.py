"""
DEMO ONLY: Mock Vendor Responder

Simulates a vendor customer support inbox for the recorded demo.
Receives inbound negotiation emails and replies with realistic canned responses:
  - Round 1: polite refusal or small token offer
  - Round 2: partial discount (to show the agent successfully extracting a win)

This lets the demo show the full Pub/Sub → agent-wake → decision → resolution path
using real production code, without contacting any actual vendor support lines.

IMPORTANT: This module is NEVER active in production. It is invoked only via
the /mock/vendor-reply FastAPI endpoint, which must be disabled in prod.
"""

import logging
import os
import time

from src.agent.tools.email_tool import _gmail_service, _build_message

log = logging.getLogger(__name__)

# Canned responses keyed by negotiation round
_ROUND_1_RESPONSE = """
Thank you for contacting us.

We appreciate your loyalty and understand that managing costs is important.
At this time, we are unable to apply a promotional discount to your account
as it does not currently qualify for our retention offers.

Your current monthly charge of {amount} reflects the full value of your
{vendor} subscription.

We apologize for any inconvenience and hope you continue to enjoy our service.

Best regards,
{vendor} Customer Support
"""

_ROUND_2_RESPONSE = """
Thank you for following up.

We have reviewed your account and, as a valued customer, we are pleased to
offer you a special retention discount of 20% off your monthly rate.

Your new monthly charge would be ${new_amount:.2f} instead of ${original_amount:.2f}.

This offer is valid for the next 12 months. To accept, simply reply to this
email and we will apply the discount to your next billing cycle.

We value your business and hope this helps.

Best regards,
{vendor} Customer Support (Retention Team)
"""


def send_mock_reply(
    thread_id: str,
    to_address: str,
    vendor_name: str,
    original_amount: float,
    round_number: int,
) -> dict:
    """
    Send a mock vendor reply into an existing Gmail thread.
    This triggers the Gmail watch → Pub/Sub → agent-wake path identically
    to a real vendor reply.

    Args:
        thread_id: The Gmail thread ID to reply into.
        to_address: The negotiation inbox address (our side).
        vendor_name: Vendor name for personalising the canned response.
        original_amount: The original bill amount.
        round_number: 1 = initial refusal, 2+ = partial discount offer.

    Returns:
        {"message_id": str, "thread_id": str}
    """
    mock_vendor_email = os.environ.get("MOCK_VENDOR_EMAIL", "mock-vendor@example.com")

    if round_number <= 1:
        body = _ROUND_1_RESPONSE.format(
            vendor=vendor_name,
            amount=f"${original_amount:.2f}",
        )
        subject = f"Re: Billing inquiry — {vendor_name} account"
    else:
        new_amount = original_amount * 0.80  # 20% discount
        body = _ROUND_2_RESPONSE.format(
            vendor=vendor_name,
            original_amount=original_amount,
            new_amount=new_amount,
        )
        subject = f"Re: Billing inquiry — {vendor_name} account"

    svc = _gmail_service()

    # Build message FROM mock vendor TO our inbox, replying in the same thread
    import base64
    from email.mime.text import MIMEText

    mime = MIMEText(body)
    mime["to"] = to_address
    mime["from"] = mock_vendor_email
    mime["subject"] = subject
    raw = base64.urlsafe_b64encode(mime.as_bytes()).decode()

    sent = svc.users().messages().send(
        userId="me",
        body={"raw": raw, "threadId": thread_id},
    ).execute()

    log.info(
        "[MOCK VENDOR] Sent round-%d reply to thread %s (msg %s)",
        round_number, thread_id, sent.get("id"),
    )
    return {"message_id": sent.get("id"), "thread_id": sent.get("threadId")}
