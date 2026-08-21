"""
Pub/Sub message deduplication via Firestore.

Cloud Pub/Sub guarantees at-least-once delivery — the same push notification
can arrive more than once. Without deduplication, a duplicate would call
resume_negotiation twice, potentially double-sending emails or double-notifying
the user.

We store processed message IDs in a Firestore 'processed_pubsub_messages'
collection with a TTL-style expiry field. Documents older than DEDUP_TTL_HOURS
are cleaned up by the watchdog (or can be purged by a Cloud Scheduler job).
"""

import logging
import os
from datetime import datetime, timedelta

from google.cloud import firestore

_COLLECTION = "processed_pubsub_messages"
DEDUP_TTL_HOURS = 48  # messages older than this are safe to re-process (won't happen in practice)

log = logging.getLogger(__name__)


def _client() -> firestore.Client:
    return firestore.Client(
        project=os.environ["GCP_PROJECT_ID"],
        database=os.environ.get("FIRESTORE_DATABASE", "(default)"),
    )


def is_already_processed(message_id: str) -> bool:
    """
    Return True if this Pub/Sub message ID was already processed.
    Uses a Firestore read — fast and consistent within a single region.
    """
    db = _client()
    doc = db.collection(_COLLECTION).document(message_id).get()
    return doc.exists


def mark_processed(message_id: str) -> None:
    """Record a message ID as processed. Idempotent (safe to call twice)."""
    db = _client()
    db.collection(_COLLECTION).document(message_id).set({
        "message_id": message_id,
        "processed_at": datetime.utcnow().isoformat(),
        "expires_at": (datetime.utcnow() + timedelta(hours=DEDUP_TTL_HOURS)).isoformat(),
    })


def purge_expired(batch_size: int = 500) -> int:
    """
    Delete dedup records older than DEDUP_TTL_HOURS.
    Called by the watchdog endpoint — not time-critical.
    Returns count of deleted documents.
    """
    db = _client()
    cutoff = (datetime.utcnow() - timedelta(hours=DEDUP_TTL_HOURS)).isoformat()
    query = (
        db.collection(_COLLECTION)
        .where("processed_at", "<", cutoff)
        .limit(batch_size)
    )
    docs = list(query.stream())
    batch = db.batch()
    for doc in docs:
        batch.delete(doc.reference)
    if docs:
        batch.commit()
    log.info("Purged %d expired dedup records", len(docs))
    return len(docs)
