#!/bin/bash
# Set up Cloud Scheduler jobs for:
#   1. Daily watchdog (timeout stale negotiations)
#   2. Weekly Gmail watch renewal
#
# Run after first deploy: bash scripts/setup_scheduler.sh

set -euo pipefail

PROJECT_ID="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID}"
REGION="${GCP_REGION:-us-central1}"
SERVICE_NAME="bill-whisperer"

SERVICE_URL=$(gcloud run services describe "${SERVICE_NAME}" \
  --region "${REGION}" \
  --format="value(status.url)" \
  --project "${PROJECT_ID}")

PUBSUB_TOPIC="projects/${PROJECT_ID}/topics/gmail-push-notifications"

echo "==> Service URL: ${SERVICE_URL}"

# Cloud Scheduler needs a service account to call Cloud Run
SA_NAME="bill-whisperer-scheduler"
SA_EMAIL="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"

echo "==> Creating scheduler service account..."
gcloud iam service-accounts create "${SA_NAME}" \
  --display-name="Bill Whisperer Cloud Scheduler" \
  --project "${PROJECT_ID}" 2>/dev/null || echo "Service account already exists"

echo "==> Granting Cloud Run invoker role..."
gcloud run services add-iam-policy-binding "${SERVICE_NAME}" \
  --region="${REGION}" \
  --member="serviceAccount:${SA_EMAIL}" \
  --role="roles/run.invoker" \
  --project "${PROJECT_ID}"

echo "==> Creating daily watchdog job (09:00 UTC)..."
gcloud scheduler jobs create http bill-whisperer-watchdog \
  --location="${REGION}" \
  --schedule="0 9 * * *" \
  --uri="${SERVICE_URL}/watchdog" \
  --http-method=POST \
  --oidc-service-account-email="${SA_EMAIL}" \
  --oidc-token-audience="${SERVICE_URL}" \
  --project "${PROJECT_ID}" 2>/dev/null || \
gcloud scheduler jobs update http bill-whisperer-watchdog \
  --location="${REGION}" \
  --schedule="0 9 * * *" \
  --uri="${SERVICE_URL}/watchdog" \
  --http-method=POST \
  --oidc-service-account-email="${SA_EMAIL}" \
  --oidc-token-audience="${SERVICE_URL}" \
  --project "${PROJECT_ID}"

echo "==> Creating weekly Gmail watch renewal job (Mon 08:00 UTC)..."
gcloud scheduler jobs create http bill-whisperer-renew-watch \
  --location="${REGION}" \
  --schedule="0 8 * * 1" \
  --uri="${SERVICE_URL}/renew-gmail-watch" \
  --http-method=POST \
  --message-body="{\"pubsub_topic\": \"${PUBSUB_TOPIC}\"}" \
  --headers="Content-Type=application/json" \
  --oidc-service-account-email="${SA_EMAIL}" \
  --oidc-token-audience="${SERVICE_URL}" \
  --project "${PROJECT_ID}" 2>/dev/null || \
gcloud scheduler jobs update http bill-whisperer-renew-watch \
  --location="${REGION}" \
  --schedule="0 8 * * 1" \
  --uri="${SERVICE_URL}/renew-gmail-watch" \
  --http-method=POST \
  --message-body="{\"pubsub_topic\": \"${PUBSUB_TOPIC}\"}" \
  --headers="Content-Type=application/json" \
  --oidc-service-account-email="${SA_EMAIL}" \
  --oidc-token-audience="${SERVICE_URL}" \
  --project "${PROJECT_ID}"

echo ""
echo "==> Cloud Scheduler jobs created:"
gcloud scheduler jobs list --location="${REGION}" --project="${PROJECT_ID}"
echo ""
echo "    Watchdog:      daily at 09:00 UTC → POST ${SERVICE_URL}/watchdog"
echo "    Watch renewal: Mondays 08:00 UTC  → POST ${SERVICE_URL}/renew-gmail-watch"
echo ""
echo "    Test watchdog now:"
echo "    gcloud scheduler jobs run bill-whisperer-watchdog --location=${REGION}"
