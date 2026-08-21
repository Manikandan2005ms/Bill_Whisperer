"""
Bill Whisperer — FastAPI entrypoint for Cloud Run.

Endpoints:
  POST /negotiate          Start a new negotiation from a bill image or text
  POST /pubsub/gmail-push  Receive Pub/Sub push from Gmail watch (wakes agent)
  POST /mock/vendor-reply  DEMO ONLY — trigger a mock vendor response
  GET  /health             Health check
  GET  /negotiations/{id}  Fetch negotiation status
"""

import logging
import os
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

from src.agent.agent import start_negotiation
from src.pubsub.gmail_watch_handler import handle_pubsub_push
from src.pubsub.watchdog import run_watchdog
from src.agent.tools.firestore_tool import get_negotiation, update_negotiation_state
from src.agent.tools.email_tool import setup_gmail_watch

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

app = FastAPI(
    title="Bill Whisperer",
    description=(
        "Autonomous bill negotiation agent. "
        "Snap a photo of a bill; your agent negotiates it down while you sleep."
    ),
    version="0.1.0",
)

_IS_PRODUCTION = os.environ.get("ENVIRONMENT", "development") == "production"


# ── Request / response models ─────────────────────────────────────────────────

class NegotiateRequest(BaseModel):
    user_id: str
    image_base64: Optional[str] = None   # base64-encoded bill image
    text: Optional[str] = None           # raw bill text (alternative to image)


class MockVendorRequest(BaseModel):
    thread_id: str
    to_address: str
    vendor_name: str
    original_amount: float
    round_number: int = 1


class SetupWatchRequest(BaseModel):
    pubsub_topic: str   # e.g. "projects/my-project/topics/gmail-push-notifications"


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok", "service": "bill-whisperer"}


@app.post("/negotiate")
def negotiate(req: NegotiateRequest):
    """
    Start a new bill negotiation.
    Provide either image_base64 (bill photo) or text (forwarded email body).
    Returns negotiation_id for async tracking.
    """
    if not req.image_base64 and not req.text:
        raise HTTPException(status_code=400, detail="Provide image_base64 or text")

    try:
        result = start_negotiation(
            user_id=req.user_id,
            image_base64=req.image_base64,
            text=req.text,
        )
        return result
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        log.exception("Negotiation start failed: %s", exc)
        raise HTTPException(status_code=500, detail="Negotiation failed to start")


@app.get("/negotiations/{negotiation_id}")
def get_negotiation_status(negotiation_id: str):
    """Fetch the current state of a negotiation."""
    try:
        record = get_negotiation(negotiation_id)
        return record.to_dict()
    except KeyError:
        raise HTTPException(status_code=404, detail="Negotiation not found")


@app.post("/pubsub/gmail-push")
async def gmail_push(request: Request):
    """
    Cloud Pub/Sub push endpoint for Gmail watch notifications.
    Gmail calls this when new mail arrives in the watched inbox.
    The agent is idle until this arrives — this is the async wake event.
    Always returns 200 so Pub/Sub does not retry on transient failures.
    """
    body = await request.json()
    result = handle_pubsub_push(body)
    return result


@app.post("/setup-gmail-watch")
def setup_watch(req: SetupWatchRequest):
    """
    Register (or renew) the Gmail push notification watch.
    Call once after deploy; re-call every 7 days (Gmail watches expire).
    """
    result = setup_gmail_watch(req.pubsub_topic)
    return result


@app.post("/watchdog")
def watchdog():
    """
    Timeout watchdog — called by Cloud Scheduler (daily).
    Finds negotiations stuck in 'waiting'/'sent' longer than NEGOTIATION_TIMEOUT_DAYS
    and resolves them as timed_out, notifying the user.
    Safe to call manually for testing.
    """
    try:
        result = run_watchdog()
        return result
    except Exception as exc:
        log.exception("Watchdog error: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/renew-gmail-watch")
def renew_gmail_watch(req: SetupWatchRequest):
    """
    Renew the Gmail push notification watch (expires every 7 days).
    Called by Cloud Scheduler — identical to /setup-gmail-watch but
    exists as a separate endpoint so Cloud Scheduler can target it
    without also triggering first-time Pub/Sub setup.
    """
    result = setup_gmail_watch(req.pubsub_topic)
    log.info("Gmail watch renewed: %s", result)
    return result


@app.post("/mock/vendor-reply")
def mock_vendor_reply(req: MockVendorRequest):
    """
    DEMO ONLY — sends a canned vendor reply into an existing Gmail thread
    to trigger the Pub/Sub → agent-wake path without contacting a real vendor.

    Disabled in production (ENVIRONMENT=production).
    """
    if _IS_PRODUCTION:
        raise HTTPException(
            status_code=403,
            detail="Mock vendor endpoint is disabled in production",
        )

    from src.mock_vendor.mock_vendor_agent import send_mock_reply

    result = send_mock_reply(
        thread_id=req.thread_id,
        to_address=req.to_address,
        vendor_name=req.vendor_name,
        original_amount=req.original_amount,
        round_number=req.round_number,
    )
    return result
