# Bill Whisperer — Demo Recording Guide

> Day 12 checklist. Record the demo video before Aug 28 12:00 PM PT.

---

## Before you hit record

### 1. Deploy (if not already live)

```bash
export GCP_PROJECT_ID=your-project-id
bash scripts/deploy.sh
```

```bash
export SERVICE_URL=$(gcloud run services describe bill-whisperer \
  --region us-central1 --format="value(status.url)")
echo $SERVICE_URL   # confirm it printed a URL
```

### 2. Wire Pub/Sub and Gmail watch

```bash
bash scripts/setup_pubsub.sh
```

### 3. Run the local demo first (no credentials needed)

Confirm the local flow still works:

```bash
python scripts/local_demo.py
```

Expected output: five colored steps → green WhatsApp block → `✓ DEMO COMPLETE`.

---

## Screen layout (record at 1080p or higher)

Split your screen into four quadrants:

| Top-left | Top-right |
|---|---|
| **Terminal** — demo_live.sh output | **GCP Console → Cloud Run → Logs** |
| **Bottom-left** | **Bottom-right** |
| **GCP Console → Firestore** | **WhatsApp / Twilio Console** |

The hackathon requires the Cloud Run URL and Vertex AI model logs visible on-screen.
Make sure the Cloud Run logs stream live (set filter: `resource.type="cloud_run_revision"`).

---

## Recording script (exactly what to show)

### Segment 1 — Setup proof (30 s)

- Show Cloud Run services list (GCP Console → Cloud Run). Service URL visible.
- Show Firestore collections (GCP Console → Firestore). `negotiations` collection may be empty — that's fine.

### Segment 2 — Run the demo (2–3 min)

Open a terminal and run:

```bash
SERVICE_URL=https://YOUR_SERVICE.run.app bash scripts/demo_live.sh
```

The script does:

| Step | What happens |
|---|---|
| 1 | Health check → `{"status": "ok"}` |
| 2 | `POST /negotiate` with Netflix bill text → agent extracts, sends email, Firestore `state=waiting` |
| 3 | `GET /negotiations/{id}` → confirms `state: waiting` |
| 4 | `POST /mock/vendor-reply` round 1 → mock vendor sends refusal into Gmail thread → Pub/Sub push → Cloud Run logs show agent waking |
| 5 | `GET` → `state: countered, round_count: 1` |
| 6 | `POST /mock/vendor-reply` round 2 → vendor offers 20% discount → Pub/Sub → agent accepts |
| 7 | `GET` → `state: resolved, final_amount: 18.39` |

### Segment 3 — GCP proof (30 s)

- **Cloud Run logs**: pause on a log line showing `resume_negotiation` or `Gemini model: gemini-1.5-pro`.
- **Firestore**: click into the resolved negotiation document. Show: `state: resolved`, `resolution_summary`, `round_count: 2`.
- **Vertex AI** (optional): GCP Console → Vertex AI → Model Garden → Usage. Shows API calls.

### Segment 4 — WhatsApp notification (15 s)

Show the Twilio console (console.twilio.com → Messaging → Logs) or a phone screenshot showing:

> 🤖 *Bill Whisperer*
>
> Great news! Netflix agreed to reduce your bill from $22.99 to $18.39/month — saving you $4.60/month.

---

## If something goes wrong

**`/mock/vendor-reply` returns 403**: `ENVIRONMENT` is set to `production`. Redeploy with `ENVIRONMENT=development` or test locally with `local_demo.py`.

**Pub/Sub push not arriving**: Check that `setup_pubsub.sh` ran and the push subscription URL matches the deployed Cloud Run URL. Run `gcloud pubsub subscriptions list` and verify the push endpoint.

**Gmail watch expired**: Run `curl -X POST $SERVICE_URL/setup-gmail-watch`. Watches expire every 7 days.

**Gemini returns errors**: Check that `VERTEX_AI_LOCATION` matches the region where Vertex AI is enabled and that the service account has `roles/aiplatform.user`.

---

## Devpost upload checklist

- [ ] Video uploaded (MP4 or YouTube link)
- [ ] Cloud Run URL visible in video at least once
- [ ] Firestore document visible in video showing `state: resolved`
- [ ] `architecture.svg` (or PNG export) attached as the project image
- [ ] All seven sections of `devpost.md` pasted into the Devpost form
- [ ] GitHub repo URL added (mark as public before submitting)
- [ ] Built With tags added: `google-adk`, `gemini-1.5-pro`, `vertex-ai`, `cloud-run`, `cloud-pub-sub`, `firestore`, `gmail-api`, `twilio`
- [ ] $150 GCP credit form submitted (separate from Devpost — check hackathon rules page)

---

*Submission deadline: Aug 28, 2026 12:00 PM PT*
*Account: mani@wiselytechnologies.com*
