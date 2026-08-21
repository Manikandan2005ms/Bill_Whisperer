"""
Pub/Sub push handler for Gmail watch notifications.

Gmail's push notification sends a base64-encoded message to this endpoint
whenever new mail arrives in the watched inbox. We decode it, find the
relevant thread, and wake the negotiation agent.

This is the architectural centerpiece: the agent goes idle after sending
an email and is woken only by this event — hours or days later.
"""

import base64
import json
import logging
from typing import Optional

from src.agent.agent import resume_negotiation
from src.agent.tools.email_tool import _gmail_service

log = logging.getLogger(__name__)

# Lazy import to avoid hard dependency during tests that mock Firestore
def _get_idempotency():
    from src.pubsub.idempotency import is_already_processed, mark_processed
    return is_already_processed, mark_processed


def handle_pubsub_push(push_data: dict) -> dict:
    """
    Process a Pub/Sub push message from Gmail watch.

    Args:
        push_data: The decoded JSON body of the Cloud Run POST request.
                   Expected shape:
                   {
                     "message": {
                       "data": "<base64-encoded JSON>",
                       "messageId": "...",
                       "publishTime": "..."
                     },
                     "subscription": "..."
                   }

    Returns:
        Action result dict from resume_negotiation, or {"status": "ignored"}.
    """
    try:
        message = push_data.get("message", {})
        encoded = message.get("data", "")
        if not encoded:
            log.warning("Pub/Sub message has no data field")
            return {"status": "ignored", "reason": "no_data"}

        message_id = message.get("messageId", "")

        # Deduplication: Pub/Sub delivers at-least-once; skip already-processed messages.
        # We use a lazy import so unit tests can mock this without Firestore.
        use_dedup = bool(message_id)
        if use_dedup:
            try:
                is_already_processed, mark_processed = _get_idempotency()
                if is_already_processed(message_id):
                    log.info("Duplicate Pub/Sub message %s — skipping", message_id)
                    return {"status": "ignored", "reason": "duplicate"}
            except Exception:
                # If Firestore is unavailable, proceed without dedup (prefer liveness)
                log.warning("Idempotency check unavailable; processing without dedup")
                use_dedup = False

        decoded = base64.urlsafe_b64decode(encoded + "==").decode("utf-8")
        notification = json.loads(decoded)

        # Gmail sends: {"emailAddress": "...", "historyId": <int>}
        email_address = notification.get("emailAddress")
        history_id = notification.get("historyId")
        log.info("Gmail push received for %s, historyId=%s", email_address, history_id)

        # Resolve which thread(s) received new mail from this historyId
        thread_ids = _get_new_reply_threads(history_id)
        if not thread_ids:
            log.info("No new inbound replies in historyId %s", history_id)
            return {"status": "ignored", "reason": "no_new_replies"}

        results = []
        for thread_id in thread_ids:
            try:
                result = resume_negotiation(thread_id)
                results.append(result)
            except KeyError:
                # Not a thread we're tracking — ignore
                log.debug("Thread %s not tracked by any negotiation", thread_id)

        # Mark processed only after successful handling
        if use_dedup and results is not None:
            try:
                _, mark_processed = _get_idempotency()
                mark_processed(message_id)
            except Exception:
                log.warning("Failed to mark message %s as processed", message_id)

        return {"status": "processed", "results": results}

    except Exception as exc:
        log.exception("Error handling Pub/Sub push: %s", exc)
        # Return 200 so Pub/Sub doesn't retry indefinitely on a permanent error.
        # The error is logged and visible in Cloud Logging.
        return {"status": "error", "detail": str(exc)}


def _get_new_reply_threads(history_id: int) -> list[str]:
    """
    Use the Gmail History API to find message IDs added since history_id
    that are INBOUND (not sent by us).

    Returns list of thread IDs with new inbound messages.
    """
    svc = _gmail_service()
    try:
        history = (
            svc.users()
            .history()
            .list(
                userId="me",
                startHistoryId=str(history_id),
                historyTypes=["messageAdded"],
                labelId="INBOX",
            )
            .execute()
        )
    except Exception as exc:
        log.error("Gmail History API error: %s", exc)
        return []

    thread_ids: list[str] = []
    for record in history.get("history", []):
        for added in record.get("messagesAdded", []):
            msg = added.get("message", {})
            # Only messages in INBOX (not SENT) indicate inbound mail
            labels = msg.get("labelIds", [])
            if "INBOX" in labels and "SENT" not in labels:
                tid = msg.get("threadId")
                if tid and tid not in thread_ids:
                    thread_ids.append(tid)

    return thread_ids
