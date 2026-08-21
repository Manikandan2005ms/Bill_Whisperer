"""
Tool: update_negotiation_state
Reads and writes NegotiationRecord documents in Firestore.
"""

import logging
import os
from datetime import datetime
from typing import Optional

from google.cloud import firestore

from src.agent.negotiation_state import (
    NegotiationRecord,
    NegotiationState,
    HistoryEntry,
    validate_transition,
)
from src.utils.retry import with_retry

log = logging.getLogger(__name__)

_COLLECTION = "negotiations"


def _client() -> firestore.Client:
    project = os.environ["GCP_PROJECT_ID"]
    database = os.environ.get("FIRESTORE_DATABASE", "(default)")
    return firestore.Client(project=project, database=database)


@with_retry(max_attempts=3, base_delay=1.0)
def create_negotiation(record: NegotiationRecord) -> None:
    """Persist a new NegotiationRecord to Firestore."""
    db = _client()
    now = datetime.utcnow().isoformat()
    record.created_at = now
    record.updated_at = now
    db.collection(_COLLECTION).document(record.id).set(record.to_dict())


def get_negotiation(negotiation_id: str) -> NegotiationRecord:
    """Load a NegotiationRecord from Firestore."""
    db = _client()
    doc = db.collection(_COLLECTION).document(negotiation_id).get()
    if not doc.exists:
        raise KeyError(f"Negotiation {negotiation_id} not found")
    data = doc.to_dict()
    record = NegotiationRecord(
        id=data["id"],
        user_id=data["user_id"],
        vendor_name=data["vendor_name"],
        original_amount=data["original_amount"],
        state=NegotiationState(data["state"]),
        current_offer=data.get("current_offer"),
        thread_id=data.get("thread_id"),
        history=[
            HistoryEntry(**h) for h in data.get("history", [])
        ],
        created_at=data.get("created_at"),
        updated_at=data.get("updated_at"),
        resolution_summary=data.get("resolution_summary"),
        vendor_email=data.get("vendor_email"),
        billing_terms=data.get("billing_terms"),
        round_count=data.get("round_count", 0),
    )
    return record


@with_retry(max_attempts=3, base_delay=1.0)
def update_negotiation_state(
    negotiation_id: str,
    new_state: str,
    offer: Optional[float] = None,
    summary: Optional[str] = None,
    thread_id: Optional[str] = None,
) -> dict:
    """
    Transition a negotiation to a new state and optionally record a summary.

    Args:
        negotiation_id: Firestore document ID.
        new_state: Target NegotiationState value string.
        offer: Updated offer amount if vendor made a counter-offer.
        summary: Short human-readable note to append to history.
        thread_id: Set/update Gmail thread ID if not yet stored.

    Returns:
        Updated record dict.
    """
    record = get_negotiation(negotiation_id)
    next_state = NegotiationState(new_state)
    validate_transition(record.state, next_state)

    record.state = next_state
    if offer is not None:
        record.current_offer = offer
    if summary:
        record.add_history(actor="system", summary=summary)
    if thread_id:
        record.thread_id = thread_id
    if next_state == NegotiationState.RESOLVED and summary:
        record.resolution_summary = summary

    record.updated_at = datetime.utcnow().isoformat()

    db = _client()
    db.collection(_COLLECTION).document(negotiation_id).set(record.to_dict())
    return record.to_dict()


def get_negotiation_by_thread(thread_id: str) -> Optional[NegotiationRecord]:
    """Find the negotiation record that owns a given Gmail thread."""
    db = _client()
    query = (
        db.collection(_COLLECTION)
        .where("thread_id", "==", thread_id)
        .limit(1)
    )
    docs = list(query.stream())
    if not docs:
        return None
    data = docs[0].to_dict()
    return get_negotiation(data["id"])
