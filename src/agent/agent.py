"""
Bill Whisperer ADK Agent
Orchestrates the full negotiation lifecycle: extract → send → wait → resume → notify.
"""

import os
import uuid
import logging
from typing import Optional

from google.adk.agents import Agent
from google.adk.tools import FunctionTool

from src.agent.tools.vision_tool import extract_bill
from src.agent.tools.email_tool import send_negotiation_email, read_vendor_reply
from src.agent.tools.firestore_tool import (
    create_negotiation,
    get_negotiation,
    update_negotiation_state,
    get_negotiation_by_thread,
)
from src.agent.tools.whatsapp_tool import notify_user
from src.agent.negotiation_state import NegotiationRecord, NegotiationState

log = logging.getLogger(__name__)

# ── System prompt ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """
You are Bill Whisperer, an autonomous negotiation agent. Your job is to negotiate
down or cancel a user's recurring bill by emailing the vendor on their behalf.

## Negotiation strategy (follow this exactly):
1. FIRST ROUND: Send a polite request_discount email citing loyalty and cost concerns.
   If the vendor's product should clearly be cancelled (user said so), use request_cancel.
2. SECOND ROUND: If the vendor refuses or offers less than 15% discount, escalate once.
   Reference the previous refusal and ask for a retention specialist or better offer.
3. ACCEPT: If the vendor offers ≥15% discount at any point, accept it immediately.
4. GIVE UP GRACEFULLY: After two rounds with no satisfactory offer, accept the best
   available, or cancel if no offer was made. Always tell the user the truth.

## Rules:
- Never contact real vendors outside of this system. All outbound email goes through
  the send_negotiation_email tool.
- Update Firestore after every state change using update_negotiation_state.
- Send a WhatsApp summary at the end using notify_user, win or lose.
- Keep your decision log honest — include failed attempts in history.
- If extraction fails (bad image), ask the user to try again with a clearer photo.

## Tool use:
- extract_bill: called once at the start to parse the bill image or text.
- send_negotiation_email: called to send each outbound email.
- read_vendor_reply: called when a vendor reply arrives (triggered by Pub/Sub).
- update_negotiation_state: called after every meaningful event.
- notify_user: called exactly once at the end with the outcome summary.
"""

# ── ADK agent definition ──────────────────────────────────────────────────────

def build_agent() -> Agent:
    tools = [
        FunctionTool(extract_bill),
        FunctionTool(send_negotiation_email),
        FunctionTool(read_vendor_reply),
        FunctionTool(update_negotiation_state),
        FunctionTool(notify_user),
    ]

    agent = Agent(
        name="bill_whisperer",
        model=os.environ.get("GEMINI_MODEL", "gemini-1.5-pro"),
        description="Negotiates down or cancels recurring bills by emailing vendors.",
        instruction=SYSTEM_PROMPT,
        tools=tools,
    )
    return agent


# ── High-level orchestration functions (called by FastAPI routes) ─────────────

def start_negotiation(
    user_id: str,
    image_base64: Optional[str] = None,
    text: Optional[str] = None,
) -> dict:
    """
    Entry point: extract bill, create Firestore record, send first email.
    Returns the negotiation_id so the caller can track the async process.
    """
    # 1. Extract bill details — may raise ValueError on bad image/parse failure
    try:
        extraction = extract_bill(image_base64=image_base64, text=text)
    except ValueError as exc:
        # Surface user-friendly extraction errors immediately — no Firestore record
        # created because we have nothing meaningful to store yet.
        log.warning("Bill extraction failed for user %s: %s", user_id, exc)
        raise

    vendor_name = extraction["vendor_name"]
    amount = extraction["amount"]
    billing_terms = extraction["billing_terms"]
    vendor_email = extraction.get("vendor_support_email") or os.environ.get("MOCK_VENDOR_EMAIL")

    if not vendor_email:
        raise ValueError(
            f"No vendor support email found for '{vendor_name}'. "
            "Please provide it manually."
        )

    # 2. Create Firestore record
    negotiation_id = str(uuid.uuid4())
    record = NegotiationRecord(
        id=negotiation_id,
        user_id=user_id,
        vendor_name=vendor_name,
        original_amount=amount,
        vendor_email=vendor_email,
        billing_terms=billing_terms,
    )
    record.add_history("system", f"Bill extracted: {vendor_name} ${amount:.2f}")
    create_negotiation(record)

    # 3. Send first negotiation email
    context = {
        "vendor_name": vendor_name,
        "original_amount": amount,
        "current_offer": None,
        "round_count": 0,
    }
    try:
        result = send_negotiation_email(
            vendor_email=vendor_email,
            strategy="request_discount",
            context=context,
        )
    except Exception as exc:
        log.exception("Failed to send initial negotiation email for %s: %s", negotiation_id, exc)
        update_negotiation_state(
            negotiation_id, "error",
            summary=f"Email send failed: {exc}. Please retry.",
        )
        raise RuntimeError(f"Could not send negotiation email: {exc}") from exc

    thread_id = result["thread_id"]

    # 4. Advance state: PENDING → SENT → WAITING
    update_negotiation_state(
        negotiation_id, "sent",
        thread_id=thread_id,
        summary=f"First negotiation email sent (thread {thread_id})",
    )
    update_negotiation_state(
        negotiation_id, "waiting",
        summary="Waiting for vendor reply via Pub/Sub",
    )

    log.info("Negotiation %s started for %s; thread %s", negotiation_id, vendor_name, thread_id)
    return {
        "negotiation_id": negotiation_id,
        "vendor_name": vendor_name,
        "original_amount": amount,
        "thread_id": thread_id,
        "status": "waiting_for_vendor_reply",
    }


def resume_negotiation(thread_id: str) -> dict:
    """
    Called by the Pub/Sub handler when a vendor reply arrives.
    Reads the reply, decides next action, updates state.
    """
    record = get_negotiation_by_thread(thread_id)
    if record is None:
        raise KeyError(f"No negotiation found for thread {thread_id}")

    if record.state == NegotiationState.RESOLVED:
        log.info("Negotiation %s already resolved; ignoring duplicate Pub/Sub event", record.id)
        return {"status": "already_resolved", "negotiation_id": record.id}

    # Read vendor reply
    reply_text = read_vendor_reply(thread_id)
    if not reply_text:
        log.warning("Pub/Sub triggered but no reply found in thread %s", thread_id)
        return {"status": "no_reply_found", "negotiation_id": record.id}

    record.add_history("vendor", f"Reply received: {reply_text[:200]}")
    record.round_count += 1

    # Decide action using Gemini (via agent reasoning)
    action, extracted_offer = _analyse_vendor_reply(reply_text, record)

    context = {
        "vendor_name": record.vendor_name,
        "original_amount": record.original_amount,
        "current_offer": extracted_offer or record.current_offer,
        "round_count": record.round_count,
    }

    if action == "accept":
        final_offer = extracted_offer or record.current_offer or record.original_amount
        update_negotiation_state(
            record.id, "countered",
            offer=final_offer,
            summary=f"Vendor offered ${final_offer:.2f}; agent accepting",
        )
        send_negotiation_email(
            vendor_email=record.vendor_email,
            strategy="accept_offer",
            context={**context, "current_offer": final_offer},
            thread_id=thread_id,
        )
        savings = record.original_amount - final_offer
        summary = (
            f"Great news! {record.vendor_name} agreed to reduce your bill "
            f"from ${record.original_amount:.2f} to ${final_offer:.2f}/month — "
            f"saving you ${savings:.2f}/month."
        )
        update_negotiation_state(record.id, "resolved", summary=summary)
        notify_user(record.user_id, summary)
        return {"status": "resolved", "outcome": "success", "negotiation_id": record.id}

    if action == "escalate" and record.round_count < 2:
        update_negotiation_state(
            record.id, "countered",
            offer=extracted_offer,
            summary="Vendor refused or offered insufficient discount; escalating",
        )
        send_negotiation_email(
            vendor_email=record.vendor_email,
            strategy="escalate",
            context=context,
            thread_id=thread_id,
        )
        update_negotiation_state(record.id, "waiting", summary="Waiting for response to escalation")
        return {"status": "escalated", "negotiation_id": record.id}

    # Max rounds reached or flat refusal — resolve with whatever we have
    final_offer = extracted_offer or record.current_offer
    if final_offer and final_offer < record.original_amount:
        summary = (
            f"After two rounds, {record.vendor_name} offered ${final_offer:.2f}/month "
            f"(down from ${record.original_amount:.2f}). "
            f"Accepted as the best available offer."
        )
        outcome = "partial"
    else:
        summary = (
            f"Unfortunately, {record.vendor_name} declined to offer a discount "
            f"on your ${record.original_amount:.2f}/month bill. "
            f"Consider cancelling manually via their website."
        )
        outcome = "failed"

    update_negotiation_state(record.id, "countered", offer=final_offer, summary=summary)
    update_negotiation_state(record.id, "resolved", summary=summary)
    notify_user(record.user_id, summary)
    return {"status": "resolved", "outcome": outcome, "negotiation_id": record.id}


def _analyse_vendor_reply(reply_text: str, record: NegotiationRecord) -> tuple[str, Optional[float]]:
    """
    Use Gemini to classify the vendor reply and extract any offered amount.
    Returns: (action, offered_amount) where action in {"accept", "escalate", "give_up"}
    """
    import json
    import re
    import vertexai
    from vertexai.generative_models import GenerativeModel

    vertexai.init(
        project=os.environ["GCP_PROJECT_ID"],
        location=os.environ.get("VERTEX_AI_LOCATION", "us-central1"),
    )
    model = GenerativeModel(os.environ.get("GEMINI_MODEL", "gemini-1.5-pro"))

    prompt = f"""
Analyse the following vendor reply to a billing negotiation request.

Original bill: ${record.original_amount:.2f}/month
Negotiation round: {record.round_count}

Vendor reply:
\"\"\"
{reply_text}
\"\"\"

Respond ONLY with JSON:
{{
  "action": "accept" | "escalate" | "give_up",
  "offered_amount": <number or null>,
  "reasoning": "<one sentence>"
}}

Rules:
- "accept" if the vendor offers ≥15% discount vs ${record.original_amount:.2f}
- "escalate" if the offer is <15% discount or they refused outright (and round < 2)
- "give_up" if round ≥ 2 or vendor explicitly refuses any concession
- offered_amount: the numeric dollar amount offered, or null if none
"""

    response = model.generate_content(prompt)
    raw = response.text.strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    data = json.loads(raw)

    action = data.get("action", "give_up")
    offered = data.get("offered_amount")
    if offered is not None:
        offered = float(offered)

    # Force give_up if we've hit max rounds
    if record.round_count >= 2 and action == "escalate":
        action = "give_up"

    return action, offered
