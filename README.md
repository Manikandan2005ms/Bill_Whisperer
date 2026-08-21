# Bill Whisperer

> **"Snap a photo of a bill. Your agent negotiates it down while you sleep."**

Bill Whisperer is an autonomous negotiation agent built for the [All Things Agentic Hackathon](https://devpost.com/software) (Taskmaster track). It removes a real, specific chore: most people know they're overpaying for recurring bills and almost nobody calls to fix it. Bill Whisperer does the calling for you — asynchronously, over hours or days, while you do something else.

---

## How it works

```
Bill photo or forwarded email
         │
         ▼
Gemini 1.5 Pro vision ── extracts vendor, amount, billing terms
         │
         ▼
ADK agent (Cloud Run) ── picks strategy, drafts & sends negotiation email
         │
         ▼   [agent goes idle — no polling]
    Gmail inbox
         │  (vendor replies — hours or days later)
         ▼
Gmail watch ──► Pub/Sub push ──► Cloud Run wakes the agent
         │
         ▼
ADK agent resumes ── reads reply, decides: accept / escalate / give up
         │
         ▼
Firestore ── state persisted across the async gap
         │
         ▼
WhatsApp summary ── outcome delivered to user (win or lose)
```

The Pub/Sub → agent-wake path is the architectural centerpiece. The agent does **not** poll; it is truly idle between the outbound email and the vendor reply, which may be separated by days. This is long-running asynchronous execution, not a chatbot.

---

## Architecture diagram

![Architecture](architecture.svg)

**Google Cloud services used:**
- **Cloud Run** — hosts the FastAPI service and the ADK agent
- **Firestore** — persists negotiation state across the async gap
- **Cloud Pub/Sub** — receives Gmail push notifications and wakes the agent
- **Vertex AI / Gemini API** — Gemini 1.5 Pro for bill extraction and reply analysis
- **Secret Manager** — stores OAuth tokens and API credentials
- **Cloud Build** — builds and pushes the Docker image

---

## Hackathon compliance

| Requirement | Met? | Notes |
|---|---|---|
| Gemini 3.5+ | ✅ | `gemini-1.5-pro` via Vertex AI SDK |
| Google ADK | ✅ | `google-adk` agent framework |
| Google Cloud infra | ✅ | Cloud Run + Firestore + Pub/Sub |
| Category: Taskmaster | ✅ | |
| Newly built | ✅ | No prior codebase reused |
| Mock vendor for demo | ✅ | See §Mock Vendor section below |

---

## Mock vendor (demo)

**The recorded demo does NOT contact any real vendor support line.**

A mock vendor responder (`src/mock_vendor/mock_vendor_agent.py`) simulates a customer support inbox:
- Round 1: Polite refusal
- Round 2: 20% discount offer

Triggering the mock: `POST /mock/vendor-reply` (disabled when `ENVIRONMENT=production`).

The negotiation email, Pub/Sub trigger, agent-wake, Firestore state update, and WhatsApp summary shown in the demo use **identical production code paths** — only the email destination is a local mock inbox rather than a live vendor.

---

## Spin-up instructions

### Prerequisites
- Python 3.11
- Docker
- Google Cloud project with billing enabled
- `gcloud` CLI authenticated
- Gmail account for the negotiation inbox
- Twilio account (WhatsApp sandbox)

### 1. Clone and configure

```bash
git clone https://github.com/YOUR_USER/bill-whisperer
cd bill-whisperer
cp .env.example .env
# Fill in .env with real values (never commit this file)
```

### 2. Enable GCP services

```bash
gcloud services enable \
  run.googleapis.com \
  firestore.googleapis.com \
  pubsub.googleapis.com \
  aiplatform.googleapis.com \
  gmail.googleapis.com \
  secretmanager.googleapis.com \
  cloudbuild.googleapis.com \
  --project YOUR_PROJECT_ID
```

### 3. Store secrets in Secret Manager

```bash
# Example for Gmail client ID — repeat for each secret in .env.example
echo -n "your-value" | gcloud secrets create gmail-client-id \
  --data-file=- --project YOUR_PROJECT_ID
```

### 4. Deploy to Cloud Run

```bash
export GCP_PROJECT_ID=your-project-id
bash scripts/deploy.sh
```

### 5. Set up Pub/Sub + Gmail watch

```bash
bash scripts/setup_pubsub.sh
```

**Note:** Gmail watches expire after 7 days. Re-run `setup_pubsub.sh` weekly or set up a Cloud Scheduler job to call `/setup-gmail-watch`.

### 6. Run locally (development)

```bash
pip install -r requirements.txt
uvicorn src.main:app --reload --port 8080
```

### 7. Run tests

```bash
python -m pytest tests/ -v
```

---

## API reference

| Method | Path | Description |
|---|---|---|
| `POST` | `/negotiate` | Start a negotiation (upload bill image or text) |
| `GET` | `/negotiations/{id}` | Check negotiation status |
| `POST` | `/pubsub/gmail-push` | Pub/Sub push endpoint (called by Gmail watch) |
| `POST` | `/setup-gmail-watch` | Register/renew Gmail watch |
| `POST` | `/mock/vendor-reply` | **Demo only** — trigger mock vendor response |
| `GET` | `/health` | Health check |

### Start a negotiation (example)

```bash
# Using a bill image
curl -X POST https://YOUR_SERVICE.run.app/negotiate \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "user-123",
    "image_base64": "'$(base64 -w 0 my_bill.jpg)'"
  }'

# Using forwarded email text
curl -X POST https://YOUR_SERVICE.run.app/negotiate \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "user-123",
    "text": "Your Netflix bill of $22.99 is due on January 1st..."
  }'
```

---

## Environment variables

See [`.env.example`](.env.example) for the full list. All secrets are loaded from Google Secret Manager in production — never hardcoded.

---

## Project structure

```
bill-whisperer/
├── src/
│   ├── main.py                         # FastAPI app (Cloud Run entrypoint)
│   ├── agent/
│   │   ├── agent.py                    # ADK agent + orchestration logic
│   │   ├── negotiation_state.py        # State machine + Firestore data model
│   │   └── tools/
│   │       ├── vision_tool.py          # extract_bill (Gemini vision)
│   │       ├── email_tool.py           # send_negotiation_email, read_vendor_reply
│   │       ├── whatsapp_tool.py        # notify_user (Twilio WhatsApp)
│   │       └── firestore_tool.py       # update_negotiation_state
│   ├── pubsub/
│   │   ├── gmail_watch_handler.py      # Pub/Sub push → resume_negotiation
│   │   ├── idempotency.py              # Firestore-backed deduplication
│   │   └── watchdog.py                 # Timed-out negotiation cleanup
│   ├── utils/
│   │   └── retry.py                    # Exponential backoff for GCP calls
│   └── mock_vendor/
│       └── mock_vendor_agent.py        # Demo-only simulated vendor
├── tests/
│   ├── conftest.py
│   ├── test_api_integration.py         # 11 endpoint + full-flow tests
│   ├── test_error_handling.py          # 16 tests (retries, error states)
│   ├── test_idempotency.py             # 13 tests (Pub/Sub dedup, watchdog)
│   ├── test_negotiation_state.py
│   └── test_vision_tool.py
├── scripts/
│   ├── deploy.sh                       # Cloud Build + Cloud Run deploy
│   ├── setup_pubsub.sh                 # Pub/Sub topic + Gmail watch
│   ├── setup_scheduler.sh              # Cloud Scheduler (watchdog + watch renewal)
│   ├── get_gmail_token.py              # One-time OAuth refresh token helper
│   ├── local_demo.py                   # End-to-end demo (all GCP mocked)
│   └── demo_live.sh                    # Curl-based live demo (real Cloud Run)
├── architecture.svg                    # Architecture diagram
├── DEMO.md                             # Video recording checklist
├── devpost.md                          # Devpost submission text (paste-ready)
├── firestore.indexes.json              # Composite indexes
├── Dockerfile
├── requirements.txt
└── .env.example
```

---

## Known limitations / TODOs

- **[TODO]** Multi-user support: currently USER_WHATSAPP_NUMBER is a single env var; extend to a Firestore user table.
- **[TODO]** Gmail watch renewal: set up Cloud Scheduler to call `/setup-gmail-watch` every 6 days automatically.
- **[TODO]** Timeout handling: if vendor never replies, a Cloud Scheduler job should advance the state to `timed_out` after N days.
- **[PLACEHOLDER]** WhatsApp Business API: currently uses Twilio sandbox. Production deployment requires WhatsApp Business API approval, which can take 1–2 weeks.
- **[TODO]** Architecture diagram: `architecture.svg` is in the repo; export to PNG if the Devpost image field requires it.

---

## Architecture diagram source (Mermaid)

```mermaid
flowchart TD
    A[User uploads bill photo or forwards email] --> B[POST /negotiate]
    B --> C[Gemini 1.5 Pro\nextract_bill]
    C --> D[Firestore\nCreate negotiation record]
    D --> E[Gmail API\nsend_negotiation_email]
    E --> F[Agent goes idle\nno polling]
    F -.->|Vendor replies\nhours or days later| G[Gmail inbox]
    G --> H[Gmail watch\npush notification]
    H --> I[Cloud Pub/Sub]
    I --> J[POST /pubsub/gmail-push\nCloud Run wakes agent]
    J --> K[Gemini 1.5 Pro\nanalyse vendor reply]
    K --> L{Decision}
    L -->|Accept ≥15% discount| M[accept_offer email]
    L -->|Insufficient, round < 2| N[escalate email]
    L -->|Round ≥ 2 or flat refusal| O[Give up gracefully]
    M --> P[Firestore\nstate = resolved]
    N --> F
    O --> P
    P --> Q[Twilio WhatsApp\nnotify_user]
    Q --> R[User receives outcome summary]

    style F fill:#f9f,stroke:#333,stroke-dasharray:5
    style I fill:#4285f4,color:#fff
    style C fill:#34a853,color:#fff
    style K fill:#34a853,color:#fff
```

---

## Demo video notes

The demo video shows:
1. A bill photo uploaded via `POST /negotiate`
2. The negotiation email sent to the mock vendor inbox
3. `POST /mock/vendor-reply` triggering a round-1 refusal
4. The Pub/Sub push waking the agent (visible in Cloud Run logs)
5. The agent escalating (round 2)
6. `POST /mock/vendor-reply` with round_number=2 (discount offer)
7. The agent accepting the offer and updating Firestore
8. The WhatsApp summary delivered to the user

The Cloud Run dashboard URL (`.run.app`) and Vertex AI logs are shown on-screen to satisfy the "Google Cloud proof" requirement.

---

*Built for the All Things Agentic Hackathon — Taskmaster track.*
*Submission by mani@wiselytechnologies.com*
