#!/bin/bash
# Set up Pub/Sub topic and Gmail watch subscription for Bill Whisperer.
# Run once after first deployment: bash scripts/setup_pubsub.sh

set -euo pipefail

PROJECT_ID="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID}"
REGION="${GCP_REGION:-us-central1}"
SERVICE_NAME="bill-whisperer"
TOPIC="gmail-push-notifications"
SUBSCRIPTION="gmail-push-sub"

SERVICE_URL=$(gcloud run services describe "${SERVICE_NAME}" \
  --region "${REGION}" \
  --format="value(status.url)" \
  --project "${PROJECT_ID}")

echo "==> Service URL: ${SERVICE_URL}"

echo "==> Creating Pub/Sub topic..."
gcloud pubsub topics create "${TOPIC}" \
  --project "${PROJECT_ID}" 2>/dev/null || echo "Topic already exists"

echo "==> Granting Gmail publish permission on topic..."
# Gmail needs to publish to our topic
gcloud pubsub topics add-iam-policy-binding "${TOPIC}" \
  --member="serviceAccount:gmail-api-push@system.gserviceaccount.com" \
  --role="roles/pubsub.publisher" \
  --project "${PROJECT_ID}"

echo "==> Creating push subscription → Cloud Run..."
gcloud pubsub subscriptions create "${SUBSCRIPTION}" \
  --topic "${TOPIC}" \
  --push-endpoint="${SERVICE_URL}/pubsub/gmail-push" \
  --ack-deadline=60 \
  --project "${PROJECT_ID}" 2>/dev/null || echo "Subscription already exists"

FULL_TOPIC="projects/${PROJECT_ID}/topics/${TOPIC}"
echo "==> Registering Gmail watch via /setup-gmail-watch endpoint..."
curl -s -X POST "${SERVICE_URL}/setup-gmail-watch" \
  -H "Content-Type: application/json" \
  -d "{\"pubsub_topic\": \"${FULL_TOPIC}\"}" | python3 -m json.tool

echo ""
echo "==> Pub/Sub + Gmail watch setup complete."
echo "    Topic:        projects/${PROJECT_ID}/topics/${TOPIC}"
echo "    Subscription: projects/${PROJECT_ID}/subscriptions/${SUBSCRIPTION}"
echo "    Push URL:     ${SERVICE_URL}/pubsub/gmail-push"
echo ""
echo "    NOTE: Gmail watches expire after 7 days."
echo "    Re-run this script or call /setup-gmail-watch to renew."
