# Bill Whisperer — Devpost Submission

> **Paste each section below into the corresponding Devpost field.**
> Submission email: mani@wiselytechnologies.com · Deadline: Aug 28, 2026 12:00 PM PT

---

## Project name

Bill Whisperer

---

## Tagline (one line)

Snap a photo of a bill. Your agent negotiates it down while you sleep.

---

## Inspiration

Most people know they're overpaying for their streaming, internet, or insurance bills. Almost nobody calls to do anything about it. The friction is real: you have to wait on hold, explain yourself to a retention agent, and negotiate in real time — and that assumes you even remember to try.

The insight behind Bill Whisperer is that email negotiation is actually well-suited to autonomous agents. Vendors respond to written requests on their own schedule. The outcome is deterministic enough (offer / refuse / discount amount) to classify with a language model. And the whole conversation can happen asynchronously over hours or days — which is exactly what modern serverless infrastructure is built for.

We wanted to build something that demonstrated the *real* value of agentic AI: not a smarter chatbot, but a system that handles a complete multi-step task and comes back to you when it's done.

---

## What it does

1. **Upload a bill** — photo or forwarded renewal email — to `POST /negotiate`.
2. **Gemini 1.5 Pro** reads the bill via vision API and extracts vendor name, monthly amount, billing terms, and support email.
3. **The ADK agent** picks a strategy (`request_discount`, `request_cancel`, or `escalate`), drafts a negotiation email, and sends it via the Gmail API.
4. **The agent goes fully idle.** No polling, no open connection, no compute cost. Firestore holds the negotiation state (`WAITING`).
5. **The vendor replies** — hours or days later.
6. **Gmail Watch** detects the new message and publishes a push notification to **Cloud Pub/Sub**.
7. **Cloud Run** receives the push, wakes the agent, and calls `resume_negotiation()`.
8. **Gemini 1.5 Pro** reads the vendor reply and classifies it: accept the offer, escalate once more, or give up gracefully.
9. **WhatsApp** (Twilio sandbox) delivers the outcome summary to the user — win or lose.

The Pub/Sub → agent-wake path is the architectural centerpiece. This is long-running asynchronous execution, not a chatbot.

---

## How we built it

**Agent framework:** Google ADK (`google-adk`) — the agent's tools map directly to the negotiation lifecycle: `extract_bill`, `send_negotiation_email`, `read_vendor_reply`, `update_negotiation_state`, `notify_user`.

**AI:** Gemini 1.5 Pro via Vertex AI SDK — used for two distinct tasks: vision-based bill extraction (round 1) and structured reply classification (round 2). Both calls return JSON with validated required fields.

**Async wake mechanism:** Gmail Watch registers a push subscription on the negotiation inbox. When a vendor reply arrives, Gmail publishes to a Cloud Pub/Sub topic. A push subscription delivers an HTTP POST to Cloud Run's `/pubsub/gmail-push` endpoint — no polling, no cron job running every minute.

**State machine:** Negotiation moves through `PENDING → SENT → WAITING → COUNTERED → RESOLVED` (plus `TIMED_OUT` and terminal `ERROR`). Firestore persists the full record — state, history, round count, offers — across the async gap between outbound email and vendor reply.

**Infrastructure:**
- Cloud Run (FastAPI service + ADK agent)
- Cloud Firestore (state persistence)
- Cloud Pub/Sub (async event delivery)
- Gmail API (send + watch)
- Vertex AI / Gemini (both model calls)
- Secret Manager (OAuth tokens, API keys)
- Cloud Scheduler (daily watchdog + weekly Gmail watch renewal)
- Twilio WhatsApp sandbox (user notifications)

**Demo safety:** A mock vendor responder (`src/mock_vendor/`) simulates a support inbox — round 1 refuses, round 2 offers 20% off. It sends into a real Gmail thread, triggering the real Pub/Sub path. The `/mock/vendor-reply` endpoint is disabled in production (`ENVIRONMENT=production`).

**Tests:** 56 tests covering the async Pub/Sub handler, Pub/Sub deduplication (Firestore-backed), the watchdog that resolves stale negotiations, Gmail watch lifecycle, Gemini error handling, non-fatal WhatsApp delivery, and the full demo flow.

---

## Challenges

**The async gap.** Preserving negotiation state across hours or days — with no guarantee the same Cloud Run instance handles both halves — required careful Firestore schema design and idempotent Pub/Sub processing. We added a `processed_pubsub_messages` Firestore collection to deduplicate at-least-once delivery, with 48-hour TTL purge.

**Gmail push notifications.** Gmail Watch notifications carry a `historyId`, not a message ID — you have to call the History API to enumerate new messages since the last known ID. The watch also expires every 7 days, so we added a Cloud Scheduler job to renew it weekly and a watchdog to time out negotiations where the vendor never responds.

**Non-fatal failures.** WhatsApp delivery failure must not crash a negotiation whose outcome is already in Firestore. We wrapped the entire Twilio call in a try/except that returns `{status: "failed"}` and logs without raising. Similarly, transient GCP errors (ServiceUnavailable, DeadlineExceeded) on Firestore and Vertex AI calls are retried with exponential backoff; only programming errors (ValueError, KeyError) surface immediately.

**ERROR state design.** The state machine has a terminal `ERROR` state reachable from all non-terminal states. This gives every unrecoverable failure a clean landing — the user sees the failure reason in Firestore and gets a WhatsApp explanation rather than a silent hang.

---

## Accomplishments we're proud of

- The agent is **truly idle** between the outbound email and vendor reply — not sleeping, not polling. The Pub/Sub architecture makes this work without any change to the agent's logic.
- The **mock vendor** triggers the real Pub/Sub code path, so the demo shows production infrastructure in action.
- The negotiation **never crashes silently** — WhatsApp failures are non-fatal, GCP transient errors are retried, and every failure state has a user-readable explanation.
- 56 tests, including a full end-to-end demo flow test that exercises negotiate → wait → escalate → accept → WhatsApp notify.

---

## What we learned

Gmail Watch + Pub/Sub is the right architecture for any "respond when something happens in a mailbox" problem — but it has real operational requirements (watch renewal, historyId tracking, deduplication) that add up quickly. We underestimated that surface area at first.

ADK's tool-call architecture maps cleanly to async workflows when external state (Firestore) handles the gap. The agent doesn't need to know it was paused — it just picks up the `NegotiationRecord` and continues.

---

## What's next

- **Multi-bill batching:** negotiate several bills in one session, prioritized by potential savings.
- **Learning from outcomes:** store accepted/rejected strategies per vendor category and weight future prompts accordingly.
- **Real WhatsApp Business API:** replace the Twilio sandbox with the production API (requires Meta approval).
- **Voice negotiation:** add a Twilio Voice path for vendors who only respond by phone.
- **Multi-user support:** extend `USER_WHATSAPP_NUMBER` to a Firestore user table so multiple users can share one deployment.

---

## Built With

`python` · `google-adk` · `gemini-1.5-pro` · `vertex-ai` · `fastapi` · `cloud-run` · `cloud-pub-sub` · `firestore` · `gmail-api` · `secret-manager` · `cloud-scheduler` · `cloud-build` · `twilio` · `whatsapp`

---

## Video script notes (Day 12)

The demo video should show, in order:

1. `POST /negotiate` with a Netflix bill image → show `negotiation_id` and `status: waiting_for_vendor_reply`
2. Cloud Run logs: "Negotiation started, email sent via Gmail"
3. Gmail sent folder: the negotiation email to the mock vendor
4. `POST /mock/vendor-reply` (round 1) → Cloud Run logs showing Pub/Sub push received, agent woke
5. Firestore console: negotiation state advanced to `COUNTERED`, `round_count: 1`
6. `POST /mock/vendor-reply` (round 2, discount) → Cloud Run logs: "Agent accepting 20% offer"
7. Firestore: state = `RESOLVED`, final_amount visible
8. WhatsApp: "Great news! Netflix agreed to reduce your bill from $22.99 to $18.39/month — saving you $4.60/month."

Keep the Cloud Run URL and Vertex AI model logs visible on-screen to satisfy the GCP proof requirement.
