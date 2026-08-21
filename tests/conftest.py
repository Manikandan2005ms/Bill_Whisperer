"""Shared fixtures and env setup for all tests."""

import os
import pytest

# Set all required env vars before any src imports
_ENV = {
    "GCP_PROJECT_ID": "test-project",
    "VERTEX_AI_LOCATION": "us-central1",
    "GEMINI_MODEL": "gemini-1.5-pro",
    "GMAIL_SENDER_ADDRESS": "negotiation@example.com",
    "GMAIL_REFRESH_TOKEN": "fake-refresh-token",
    "GMAIL_CLIENT_ID": "fake-client-id",
    "GMAIL_CLIENT_SECRET": "fake-client-secret",
    "TWILIO_ACCOUNT_SID": "fake-sid",
    "TWILIO_AUTH_TOKEN": "fake-auth",
    "TWILIO_WHATSAPP_FROM": "whatsapp:+14155238886",
    "USER_WHATSAPP_NUMBER": "whatsapp:+10000000000",
    "MOCK_VENDOR_EMAIL": "mock-vendor@example.com",
    "FIRESTORE_DATABASE": "(default)",
    "ENVIRONMENT": "development",
}

for k, v in _ENV.items():
    os.environ.setdefault(k, v)


@pytest.fixture
def sample_bill_text():
    return (
        "Netflix — Monthly Subscription\n"
        "Account: user@example.com\n"
        "Amount due: $22.99\n"
        "Due date: February 1, 2026\n"
        "Billing: Monthly, no contract\n"
        "Support: support@netflix.com\n"
    )


@pytest.fixture
def sample_extraction():
    return {
        "vendor_name": "Netflix",
        "amount": 22.99,
        "billing_terms": "Monthly subscription, no contract",
        "vendor_support_email": "mock-vendor@example.com",
        "currency": "USD",
    }


@pytest.fixture
def sample_record_dict():
    return {
        "id": "neg-test-001",
        "user_id": "user-123",
        "vendor_name": "Netflix",
        "original_amount": 22.99,
        "state": "waiting",
        "current_offer": None,
        "thread_id": "thread-abc123",
        "history": [
            {
                "timestamp": "2026-01-01T00:00:00",
                "actor": "system",
                "message_summary": "Bill extracted: Netflix $22.99",
            }
        ],
        "created_at": "2026-01-01T00:00:00",
        "updated_at": "2026-01-01T00:00:00",
        "resolution_summary": None,
        "vendor_email": "mock-vendor@example.com",
        "billing_terms": "Monthly subscription",
        "round_count": 1,
    }
