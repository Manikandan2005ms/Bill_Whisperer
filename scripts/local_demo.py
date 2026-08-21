"""
Local end-to-end demo runner.

Simulates the full Bill Whisperer flow in a single script using the
FastAPI TestClient + all real src code, but with:
  - Gemini vision mocked (so no API key needed for the skeleton run)
  - Gmail API mocked (no real emails sent)
  - Firestore mocked (in-memory store)
  - Twilio/WhatsApp mocked (prints instead of sending)

Run:
  python scripts/local_demo.py

To run against real GCP services, set USE_REAL_GCP=1 and ensure your
.env file is populated.
"""

import base64
import json
import os
import sys
import time
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

# ── Terminal colors ────────────────────────────────────────────────────────────
_C = {
    "reset": "\033[0m",
    "bold":  "\033[1m",
    "dim":   "\033[2m",
    "cyan":  "\033[96m",
    "green": "\033[92m",
    "amber": "\033[93m",
    "gray":  "\033[90m",
}

def _c(name, text):
    """Wrap text in an ANSI color code."""
    if not sys.stdout.isatty():
        return text  # no color in pipes / log capture
    return f"{_C.get(name, '')}{text}{_C['reset']}"

# Allow running from repo root
sys.path.insert(0, str(Path(__file__).parent.parent))

# ── Env defaults for local run ────────────────────────────────────────────────
os.environ.setdefault("GCP_PROJECT_ID", "local-demo")
os.environ.setdefault("VERTEX_AI_LOCATION", "us-central1")
os.environ.setdefault("GEMINI_MODEL", "gemini-1.5-pro")
os.environ.setdefault("GMAIL_SENDER_ADDRESS", "negotiation@example.com")
os.environ.setdefault("GMAIL_REFRESH_TOKEN", "fake")
os.environ.setdefault("GMAIL_CLIENT_ID", "fake")
os.environ.setdefault("GMAIL_CLIENT_SECRET", "fake")
os.environ.setdefault("TWILIO_ACCOUNT_SID", "fake")
os.environ.setdefault("TWILIO_AUTH_TOKEN", "fake")
os.environ.setdefault("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")
os.environ.setdefault("USER_WHATSAPP_NUMBER", "whatsapp:+10000000000")
os.environ.setdefault("MOCK_VENDOR_EMAIL", "mock-vendor@example.com")
os.environ.setdefault("FIRESTORE_DATABASE", "(default)")
os.environ.setdefault("ENVIRONMENT", "development")

USE_REAL_GCP = os.environ.get("USE_REAL_GCP") == "1"

THREAD_ID = f"local-thread-{uuid.uuid4().hex[:8]}"
NEG_ID = None  # filled in after /negotiate

# ── In-memory Firestore stand-in ──────────────────────────────────────────────
_store: dict = {}

def _fake_create(record):
    _store[record.id] = record.to_dict()

def _fake_get(nid):
    from src.agent.negotiation_state import NegotiationRecord, NegotiationState, HistoryEntry
    d = _store[nid]
    r = NegotiationRecord(
        id=d["id"], user_id=d["user_id"],
        vendor_name=d["vendor_name"], original_amount=d["original_amount"],
        state=NegotiationState(d["state"]),
        current_offer=d.get("current_offer"),
        thread_id=d.get("thread_id"),
        history=[HistoryEntry(**h) for h in d.get("history", [])],
        created_at=d.get("created_at"), updated_at=d.get("updated_at"),
        resolution_summary=d.get("resolution_summary"),
        vendor_email=d.get("vendor_email"),
        billing_terms=d.get("billing_terms"),
        round_count=d.get("round_count", 0),
    )
    return r

def _fake_update(nid, new_state, offer=None, summary=None, thread_id=None):
    from src.agent.negotiation_state import NegotiationState, validate_transition
    d = _store[nid]
    current = NegotiationState(d["state"])
    validate_transition(current, NegotiationState(new_state))
    d["state"] = new_state
    if offer is not None:
        d["current_offer"] = offer
    if thread_id:
        d["thread_id"] = thread_id
    if summary:
        d.setdefault("history", []).append({
            "timestamp": "2026-01-01T00:00:00",
            "actor": "system",
            "message_summary": summary,
        })
    if new_state == "resolved":
        d["resolution_summary"] = summary
    _store[nid] = d
    return d

def _fake_get_by_thread(tid):
    for d in _store.values():
        if d.get("thread_id") == tid:
            return _fake_get(d["id"])
    return None


def _print_step(n, label):
    time.sleep(0.6)  # pacing for screen recording
    bar = _c("cyan", "─" * 60)
    print(f"\n{bar}")
    print(_c("bold", f"  STEP {n}") + "  " + _c("cyan", label))
    print(bar)


def run_demo():
    global NEG_ID

    mode = _c("amber", "LIVE (real GCP)") if USE_REAL_GCP else _c("dim", "LOCAL (all mocked)")
    bar = _c("bold", "═" * 60)
    print(f"\n{bar}")
    print(_c("bold", "  🤖  Bill Whisperer — End-to-End Demo") + f"  [{mode}]")
    print(_c("bold", f"  Model: gemini-1.5-pro · ADK agent · Cloud Run + Pub/Sub"))
    print(bar)

    patches = []
    if not USE_REAL_GCP:
        patches = [
            patch("src.agent.agent.extract_bill", return_value={
                "vendor_name": "Netflix",
                "amount": 22.99,
                "billing_terms": "Monthly subscription, no contract",
                "vendor_support_email": "mock-vendor@example.com",
                "currency": "USD",
            }),
            patch("src.agent.agent.send_negotiation_email", return_value={
                "thread_id": THREAD_ID, "message_id": "msg-001",
            }),
            patch("src.agent.agent.create_negotiation", side_effect=_fake_create),
            patch("src.agent.agent.get_negotiation_by_thread", side_effect=_fake_get_by_thread),
            patch("src.agent.agent.update_negotiation_state", side_effect=_fake_update),
            patch("src.agent.agent.read_vendor_reply", return_value=(
                "Thank you for contacting us. We cannot offer a discount at this time."
            )),
            patch("src.agent.agent.notify_user", side_effect=lambda uid, msg: print(
                "\n" + _c("green", "─" * 60) + "\n" +
                _c("bold", "  📱  WhatsApp notification sent") + "\n" +
                _c("green", "─" * 60) + "\n" +
                _c("green", f"  {msg}") + "\n" +
                _c("green", "─" * 60)
            )),
            patch("src.agent.agent._analyse_vendor_reply", side_effect=[
                ("escalate", None),      # round 1: vendor refused
                ("accept", 18.39),       # round 2: vendor offers 20% off
            ]),
            patch("src.pubsub.gmail_watch_handler._get_new_reply_threads", return_value=[THREAD_ID]),
        ]

    for p in patches:
        p.start()

    from fastapi.testclient import TestClient
    from src.main import app
    client = TestClient(app)

    # ── Step 1: Submit bill ────────────────────────────────────────────────────
    _print_step(1, "POST /negotiate — user uploads bill text")
    r = client.post("/negotiate", json={
        "user_id": "demo-user-001",
        "text": "Netflix Monthly Plan — $22.99 due Feb 1 2026. support@netflix.com",
    })
    assert r.status_code == 200, f"Expected 200, got {r.status_code}: {r.text}"
    data = r.json()
    NEG_ID = data["negotiation_id"]
    print(json.dumps(data, indent=2))

    # ── Step 2: Check status ───────────────────────────────────────────────────
    _print_step(2, f"GET /negotiations/{NEG_ID} — should be 'waiting'")
    with patch("src.main.get_negotiation", side_effect=_fake_get):
        r = client.get(f"/negotiations/{NEG_ID}")
    assert r.status_code == 200
    print(f"  state: {r.json()['state']}")

    # ── Step 3: Pub/Sub fires (round 1 — vendor refuses) ─────────────────────
    _print_step(3, "POST /pubsub/gmail-push — simulating vendor round-1 reply (refusal)")
    notification = json.dumps({"emailAddress": "negotiation@example.com", "historyId": 1001})
    encoded = base64.urlsafe_b64encode(notification.encode()).decode()
    r = client.post("/pubsub/gmail-push", json={
        "message": {"data": encoded, "messageId": "m1", "publishTime": "2026-01-01T00:00:00Z"},
        "subscription": "projects/local/subscriptions/gmail-push-sub",
    })
    assert r.status_code == 200
    print(json.dumps(r.json(), indent=2))

    # ── Step 4: Pub/Sub fires (round 2 — vendor offers discount) ─────────────
    _print_step(4, "POST /pubsub/gmail-push — simulating vendor round-2 reply (20% discount)")
    r = client.post("/pubsub/gmail-push", json={
        "message": {"data": encoded, "messageId": "m2", "publishTime": "2026-01-01T01:00:00Z"},
        "subscription": "projects/local/subscriptions/gmail-push-sub",
    })
    assert r.status_code == 200
    result = r.json()
    print(json.dumps(result, indent=2))

    # ── Done ──────────────────────────────────────────────────────────────────
    time.sleep(0.4)
    bar = _c("green", "═" * 60)
    print(f"\n{bar}")
    print(_c("bold", _c("green", "  ✓  DEMO COMPLETE")))
    outcomes = result.get("results", [{}])
    if outcomes:
        print(_c("green", f"  Outcome: {outcomes[-1].get('outcome', 'see above')}"))
    print(bar)
    print()

    for p in patches:
        p.stop()


if __name__ == "__main__":
    run_demo()
