"""
Negotiation timeout watchdog.

Called by Cloud Scheduler (e.g. daily at 09:00 UTC) via POST /watchdog.
Finds negotiations stuck in 'waiting' or 'sent' longer than TIMEOUT_DAYS
and advances them to 'timed_out', then notifies the user.

This is the answer to: "what happens if the vendor never replies?"
"""

import logging
import os
from datetime import datetime, timedelta

from google.cloud import firestore

from src.agent.negotiation_state import NegotiationState
from src.agent.tools.firestore_tool import _client as _firestore_client, update_negotiation_state
from src.agent.tools.whatsapp_tool import notify_user

log = logging.getLogger(__name__)

TIMEOUT_DAYS = int(os.environ.get("NEGOTIATION_TIMEOUT_DAYS", "7"))
_COLLECTION = "negotiations"


def run_watchdog() -> dict:
    """
    Scan for stale negotiations and time them out.
    Returns a summary dict with counts.
    """
    db = _firestore_client()
    cutoff = (datetime.utcnow() - timedelta(days=TIMEOUT_DAYS)).isoformat()

    stale_states = [NegotiationState.SENT.value, NegotiationState.WAITING.value]
    timed_out: list[str] = []
    errors: list[str] = []

    for state_val in stale_states:
        query = (
            db.collection(_COLLECTION)
            .where("state", "==", state_val)
            .where("updated_at", "<", cutoff)
        )
        for doc in query.stream():
            data = doc.to_dict()
            nid = data["id"]
            vendor = data.get("vendor_name", "Unknown vendor")
            amount = data.get("original_amount", 0)
            user_id = data.get("user_id", "")

            try:
                update_negotiation_state(
                    nid, "timed_out",
                    summary=(
                        f"No vendor reply received within {TIMEOUT_DAYS} days. "
                        f"Negotiation timed out automatically."
                    ),
                )
                update_negotiation_state(
                    nid, "resolved",
                    summary=(
                        f"{vendor} did not respond to the negotiation request "
                        f"within {TIMEOUT_DAYS} days. Your bill of ${amount:.2f}/month "
                        f"remains unchanged. You may want to contact them directly or cancel."
                    ),
                )
                msg = (
                    f"Bill Whisperer update: {vendor} never replied to the "
                    f"negotiation request for your ${amount:.2f}/month bill. "
                    f"No change was made. You can contact them directly or try again later."
                )
                notify_user(user_id, msg)
                timed_out.append(nid)
                log.info("Timed out negotiation %s (%s)", nid, vendor)

            except Exception as exc:
                log.exception("Watchdog failed for negotiation %s: %s", nid, exc)
                errors.append(nid)

    return {
        "timed_out": timed_out,
        "timed_out_count": len(timed_out),
        "error_count": len(errors),
        "errors": errors,
        "cutoff": cutoff,
        "timeout_days": TIMEOUT_DAYS,
    }
