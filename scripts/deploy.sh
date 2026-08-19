#!/bin/bash
# Deploy Bill Whisperer to Cloud Run
# Run from the repo root: bash scripts/deploy.sh

set -euo pipefail

PROJECT_ID="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID}"
REGION="${GCP_REGION:-us-central1}"
SERVICE_NAME="bill-whisperer"
IMAGE="gcr.io/${PROJECT_ID}/${SERVICE_NAME}"

echo "==> Building and pushing Docker image..."
gcloud builds submit \
  --tag "${IMAGE}" \
  --project "${PROJECT_ID}"

echo "==> Deploying to Cloud Run..."
gcloud run deploy "${SERVICE_NAME}" \
  --image "${IMAGE}" \
  --platform managed \
  --region "${REGION}" \
  --allow-unauthenticated \
  --project "${PROJECT_ID}" \
  --set-secrets="GMAIL_CLIENT_ID=gmail-client-id:latest,\
GMAIL_CLIENT_SECRET=gmail-client-secret:latest,\
GMAIL_REFRESH_TOKEN=gmail-refresh-token:latest,\
GMAIL_SENDER_ADDRESS=gmail-sender-address:latest,\
TWILIO_ACCOUNT_SID=twilio-account-sid:latest,\
TWILIO_AUTH_TOKEN=twilio-auth-token:latest,\
USER_WHATSAPP_NUMBER=user-whatsapp-number:latest" \
  --set-env-vars="GCP_PROJECT_ID=${PROJECT_ID},\
GCP_REGION=${REGION},\
VERTEX_AI_LOCATION=${REGION},\
GEMINI_MODEL=gemini-1.5-pro,\
ENVIRONMENT=production"

echo "==> Deployment complete."
gcloud run services describe "${SERVICE_NAME}" \
  --region "${REGION}" \
  --format="value(status.url)"
