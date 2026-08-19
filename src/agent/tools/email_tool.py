"""
Tools: send_negotiation_email, read_vendor_reply
Uses Gmail API (OAuth 2.0) to send negotiation emails and read vendor replies.
"""

import base64
import os
from email.mime.text import MIMEText
from typing import Optional

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

_SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.modify",
]


def _gmail_service():
    creds = Credentials(
        token=None,
        refresh_token=os.environ["GMAIL_REFRESH_TOKEN"],
        client_id=os.environ["GMAIL_CLIENT_ID"],
        client_secret=os.environ["GMAIL_CLIENT_SECRET"],
        token_uri="https://oauth2.googleapis.com/token",
        scopes=_SCOPES,
    )
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def _build_message(to: str, subject: str, body: str, thread_id: Optional[str] = None) -> dict:
    sender = os.environ["GMAIL_SENDER_ADDRESS"]
    mime = MIMEText(body)
    mime["to"] = to
    mime["from"] = sender
    mime["subject"] = subject
    raw = base64.urlsafe_b64encode(mime.as_bytes()).decode()
    msg: dict = {"raw": raw}
    if thread_id:
        msg["threadId"] = thread_id
    return msg


def send_negotiation_email(
    vendor_email: str,
    strategy: str,
    context: dict,
    thread_id: Optional[str] = None,
) -> dict:
    """
    Draft and send a negotiation email to the vendor.

    Args:
        vendor_email: Destination address.
        strategy: One of "request_discount" | "request_cancel" | "escalate" | "accept_offer".
        context: Dict with keys: vendor_name, original_amount, current_offer, round_count.
        thread_id: Existing Gmail thread to reply into; None for a new thread.

    Returns:
        {"thread_id": str, "message_id": str}
    """
    vendor = context.get("vendor_name", "your company")
    amount = context.get("original_amount", 0)
    current = context.get("current_offer")
    round_n = context.get("round_count", 0)

    subject = _subject_for_strategy(strategy, vendor, thread_id)
    body = _body_for_strategy(strategy, vendor, amount, current, round_n)

    svc = _gmail_service()
    msg = _build_message(vendor_email, subject, body, thread_id)
    sent = svc.users().messages().send(userId="me", body=msg).execute()

    return {
        "thread_id": sent.get("threadId"),
        "message_id": sent.get("id"),
    }


def read_vendor_reply(thread_id: str) -> Optional[str]:
    """
    Return the most recent message body in a Gmail thread that was NOT sent by us.

    Args:
        thread_id: Gmail thread ID.

    Returns:
        Plain text of the vendor's reply, or None if no reply found.
    """
    svc = _gmail_service()
    our_address = os.environ["GMAIL_SENDER_ADDRESS"].lower()

    thread = svc.users().threads().get(userId="me", id=thread_id, format="full").execute()
    messages = thread.get("messages", [])

    # Walk messages in reverse order; return the first one not from us
    for msg in reversed(messages):
        headers = {h["name"].lower(): h["value"] for h in msg["payload"].get("headers", [])}
        sender = headers.get("from", "").lower()
        if our_address not in sender:
            return _extract_body(msg)

    return None


def setup_gmail_watch(pubsub_topic: str) -> dict:
    """
    Register a Gmail push notification watch so Pub/Sub is notified on new mail.
    Call once (or re-call to renew; watch expires after 7 days).

    Args:
        pubsub_topic: Full topic resource name,
                      e.g. "projects/my-project/topics/gmail-push-notifications"

    Returns:
        Gmail API watch response.
    """
    svc = _gmail_service()
    body = {
        "topicName": pubsub_topic,
        "labelIds": ["INBOX"],
    }
    return svc.users().watch(userId="me", body=body).execute()


# ── Helpers ──────────────────────────────────────────────────────────────────

def _subject_for_strategy(strategy: str, vendor: str, thread_id: Optional[str]) -> str:
    if thread_id:
        return f"Re: Billing inquiry — {vendor} account"
    templates = {
        "request_discount": f"Billing inquiry — {vendor} account",
        "request_cancel": f"Cancellation request — {vendor} account",
        "escalate": f"Escalation: billing concern — {vendor} account",
        "accept_offer": f"Re: Billing resolution — {vendor} account",
    }
    return templates.get(strategy, f"Billing inquiry — {vendor} account")


def _body_for_strategy(
    strategy: str,
    vendor: str,
    amount: float,
    current_offer: Optional[float],
    round_n: int,
) -> str:
    sender_name = "A valued customer"

    if strategy == "request_discount":
        return (
            f"Hello {vendor} Customer Support,\n\n"
            f"I am reaching out regarding my current subscription/service bill of "
            f"${amount:.2f}/month. I have been a loyal customer and am finding this "
            f"rate difficult to sustain. I would like to request a discount or a "
            f"retention offer to help reduce this cost.\n\n"
            f"Could you please advise on any available promotions, loyalty discounts, "
            f"or alternative plans that would lower my bill?\n\n"
            f"Thank you for your time.\n\n{sender_name}"
        )

    if strategy == "request_cancel":
        return (
            f"Hello {vendor} Customer Support,\n\n"
            f"I am writing to request cancellation of my account due to cost concerns. "
            f"My current bill is ${amount:.2f}/month, which is no longer within my budget.\n\n"
            f"If there is a retention offer or significant discount available, I am open "
            f"to hearing it before finalizing the cancellation. Otherwise, please proceed "
            f"with cancelling my account.\n\n"
            f"Thank you.\n\n{sender_name}"
        )

    if strategy == "escalate":
        offer_line = (
            f"The offer of ${current_offer:.2f}/month is appreciated but "
            f"does not meet my needs. "
            if current_offer else ""
        )
        return (
            f"Hello {vendor} Customer Support,\n\n"
            f"I am following up on my previous message regarding my bill of "
            f"${amount:.2f}/month. {offer_line}"
            f"I would like to escalate this request and ask if there is any additional "
            f"flexibility available, or if I may speak with a retention specialist.\n\n"
            f"If no further discount is possible, I will need to cancel my account.\n\n"
            f"Thank you.\n\n{sender_name}"
        )

    if strategy == "accept_offer":
        return (
            f"Hello {vendor} Customer Support,\n\n"
            f"Thank you for the offer of ${current_offer:.2f}/month. "
            f"I accept this rate and am happy to continue my service under these terms.\n\n"
            f"Please confirm the updated billing amount on my account.\n\n"
            f"Thank you.\n\n{sender_name}"
        )

    return f"Hello {vendor} Customer Support,\n\nI am reaching out regarding my account billing. Please advise.\n\nThank you."


def _extract_body(message: dict) -> str:
    """Pull plain-text body from a Gmail message payload."""
    payload = message.get("payload", {})

    def _decode(data: str) -> str:
        return base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")

    # Single-part message
    if "body" in payload and payload["body"].get("data"):
        return _decode(payload["body"]["data"])

    # Multi-part — find text/plain
    for part in payload.get("parts", []):
        if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
            return _decode(part["body"]["data"])

    return ""
