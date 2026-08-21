#!/usr/bin/env bash
# Bill Whisperer — live demo driver (use for screen recording against real Cloud Run)
#
# Prerequisites:
#   1. Service deployed:  bash scripts/deploy.sh
#   2. Pub/Sub wired:     bash scripts/setup_pubsub.sh
#   3. Export SERVICE_URL: export SERVICE_URL=$(gcloud run services describe bill-whisperer \
#                            --region us-central1 --format="value(status.url)")
#
# Run:
#   SERVICE_URL=https://xxx.run.app bash scripts/demo_live.sh

set -euo pipefail

SERVICE_URL="${SERVICE_URL:?Set SERVICE_URL to your Cloud Run URL}"

# ── Colors ────────────────────────────────────────────────────────────────────
CYAN="\033[96m"; BOLD="\033[1m"; GREEN="\033[92m"; DIM="\033[2m"; RESET="\033[0m"
bar() { printf "${CYAN}─%.0s${RESET}" {1..60}; echo; }
header() { bar; echo -e "${BOLD}  $1${RESET}"; bar; }
pause() { echo -e "${DIM}  (pausing ${1}s for Pub/Sub delivery...)${RESET}"; sleep "$1"; }

echo -e "\n${BOLD}═%.0s${RESET}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo -e "${BOLD}  🤖  Bill Whisperer — Live Demo${RESET}"
echo -e "${DIM}  Service: $SERVICE_URL${RESET}"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# ── Step 1: Health check ──────────────────────────────────────────────────────
header "STEP 1  Health check"
curl -s "$SERVICE_URL/health" | python3 -m json.tool
echo

# ── Step 2: Submit bill ───────────────────────────────────────────────────────
header "STEP 2  POST /negotiate — submit Netflix bill"
RESPONSE=$(curl -s -X POST "$SERVICE_URL/negotiate" \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "demo-user-001",
    "text": "Netflix Standard Plan — $22.99/month, renewing Feb 1 2026. Billing support: support@netflix.com"
  }')
echo "$RESPONSE" | python3 -m json.tool

NEG_ID=$(echo "$RESPONSE" | python3 -c "import sys,json; print(json.load(sys.stdin)['negotiation_id'])")
echo -e "${DIM}  negotiation_id: $NEG_ID${RESET}"

# ── Step 3: Check state = waiting ────────────────────────────────────────────
header "STEP 3  GET /negotiations/$NEG_ID — state should be 'waiting'"
curl -s "$SERVICE_URL/negotiations/$NEG_ID" | python3 -m json.tool
echo

# ── Step 4: Mock vendor reply — round 1 (refusal) ────────────────────────────
header "STEP 4  POST /mock/vendor-reply — round 1 (vendor refuses)"
echo -e "${DIM}  (This sends a reply into the Gmail thread and triggers the real Pub/Sub path)${RESET}"
curl -s -X POST "$SERVICE_URL/mock/vendor-reply" \
  -H "Content-Type: application/json" \
  -d "{\"negotiation_id\": \"$NEG_ID\", \"round_number\": 1}" | python3 -m json.tool
echo

pause 4

# ── Step 5: Check state = countered, round_count = 1 ─────────────────────────
header "STEP 5  GET /negotiations/$NEG_ID — round 1 processed"
curl -s "$SERVICE_URL/negotiations/$NEG_ID" | python3 -m json.tool
echo

# ── Step 6: Mock vendor reply — round 2 (20% discount) ───────────────────────
header "STEP 6  POST /mock/vendor-reply — round 2 (vendor offers 20% off)"
curl -s -X POST "$SERVICE_URL/mock/vendor-reply" \
  -H "Content-Type: application/json" \
  -d "{\"negotiation_id\": \"$NEG_ID\", \"round_number\": 2}" | python3 -m json.tool
echo

pause 4

# ── Step 7: Final state = resolved ────────────────────────────────────────────
header "STEP 7  GET /negotiations/$NEG_ID — final state"
curl -s "$SERVICE_URL/negotiations/$NEG_ID" | python3 -m json.tool
echo

# ── Done ──────────────────────────────────────────────────────────────────────
echo -e "${GREEN}${BOLD}"
echo "  ✓  DEMO COMPLETE"
echo "     Check your WhatsApp (Twilio sandbox) for the outcome notification."
echo "     Check Cloud Run logs + Firestore console for GCP proof."
echo -e "${RESET}"
