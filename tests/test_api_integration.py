"""
Integration tests for the FastAPI endpoints.
Mocks all GCP and external services — no real network calls.
Covers the full: POST /negotiate → POST /mock/vendor-reply → Pub/Sub wake path.
"""

import base64
import json
import os
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient


# ── Helpers ───────────────────────────────────────────────────────────────────

def _pubsub_payload(email: str, history_id: int) -> dict:
    notification = json.dumps({"emailAddress": email, "historyId": history_id})
    encoded = base64.urlsafe_b64encode(notification.encode()).decode()
    return {
        "message": {
            "data": encoded,
            "messageId": "msg-001",
            "publishTime": "2026-01-01T00:00:00Z",
        },
        "subscription": "projects/test/subscriptions/gmail-push-sub",
    }


# ── Tests ─────────────────────────────────────────────────────────────────────

class TestHealthEndpoint(unittest.TestCase):

    def setUp(self):
        from src.main import app
        self.client = TestClient(app)

    def test_health_returns_ok(self):
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")


class TestNegotiateEndpoint(unittest.TestCase):

    def setUp(self):
        from src.main import app
        self.client = TestClient(app)

    def test_missing_body_returns_400(self):
        r = self.client.post("/negotiate", json={"user_id": "user-1"})
        self.assertEqual(r.status_code, 400)

    @patch("src.agent.agent.update_negotiation_state")
    @patch("src.agent.agent.create_negotiation")
    @patch("src.agent.agent.send_negotiation_email")
    @patch("src.agent.agent.extract_bill")
    def test_negotiate_text_returns_negotiation_id(
        self, mock_extract, mock_send, mock_create, mock_update
    ):
        mock_extract.return_value = {
            "vendor_name": "Netflix",
            "amount": 22.99,
            "billing_terms": "Monthly",
            "vendor_support_email": "mock-vendor@example.com",
            "currency": "USD",
        }
        mock_send.return_value = {"thread_id": "thread-001", "message_id": "msg-001"}
        mock_create.return_value = None
        mock_update.return_value = {}

        r = self.client.post("/negotiate", json={
            "user_id": "user-123",
            "text": "Netflix bill $22.99",
        })

        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertIn("negotiation_id", data)
        self.assertEqual(data["vendor_name"], "Netflix")
        self.assertAlmostEqual(data["original_amount"], 22.99)
        self.assertEqual(data["thread_id"], "thread-001")
        self.assertEqual(data["status"], "waiting_for_vendor_reply")

    @patch("src.agent.agent.update_negotiation_state")
    @patch("src.agent.agent.create_negotiation")
    @patch("src.agent.agent.send_negotiation_email")
    @patch("src.agent.agent.extract_bill")
    def test_negotiate_no_vendor_email_returns_422(
        self, mock_extract, mock_send, mock_create, mock_update
    ):
        mock_extract.return_value = {
            "vendor_name": "Unknown Corp",
            "amount": 50.00,
            "billing_terms": "Monthly",
            "vendor_support_email": None,
            "currency": "USD",
        }
        # Clear MOCK_VENDOR_EMAIL so there's no fallback
        original = os.environ.pop("MOCK_VENDOR_EMAIL", None)
        try:
            r = self.client.post("/negotiate", json={
                "user_id": "user-123",
                "text": "Some bill",
            })
            self.assertEqual(r.status_code, 422)
        finally:
            if original:
                os.environ["MOCK_VENDOR_EMAIL"] = original


class TestGetNegotiationStatus(unittest.TestCase):

    def setUp(self):
        from src.main import app
        self.client = TestClient(app)

    @patch("src.main.get_negotiation")
    def test_returns_record(self, mock_get):
        from src.agent.negotiation_state import NegotiationRecord, NegotiationState
        record = NegotiationRecord(
            id="neg-001", user_id="user-1",
            vendor_name="Netflix", original_amount=22.99,
            state=NegotiationState.WAITING, thread_id="thread-001",
        )
        mock_get.return_value = record

        r = self.client.get("/negotiations/neg-001")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["id"], "neg-001")
        self.assertEqual(data["state"], "waiting")

    @patch("src.main.get_negotiation", side_effect=KeyError("not found"))
    def test_not_found_returns_404(self, mock_get):
        r = self.client.get("/negotiations/no-such-id")
        self.assertEqual(r.status_code, 404)


class TestPubSubEndpoint(unittest.TestCase):

    def setUp(self):
        from src.main import app
        self.client = TestClient(app)

    @patch("src.pubsub.gmail_watch_handler._get_new_reply_threads", return_value=[])
    def test_pubsub_always_returns_200(self, mock_threads):
        payload = _pubsub_payload("test@example.com", 12345)
        r = self.client.post("/pubsub/gmail-push", json=payload)
        self.assertEqual(r.status_code, 200)

    @patch("src.pubsub.gmail_watch_handler.resume_negotiation")
    @patch("src.pubsub.gmail_watch_handler._get_new_reply_threads", return_value=["thread-001"])
    def test_pubsub_triggers_resume(self, mock_threads, mock_resume):
        mock_resume.return_value = {"status": "resolved", "negotiation_id": "neg-1"}
        payload = _pubsub_payload("test@example.com", 12345)
        r = self.client.post("/pubsub/gmail-push", json=payload)
        self.assertEqual(r.status_code, 200)
        mock_resume.assert_called_once_with("thread-001")


class TestMockVendorEndpoint(unittest.TestCase):

    def setUp(self):
        from src.main import app
        self.client = TestClient(app)

    @patch("src.mock_vendor.mock_vendor_agent.send_mock_reply")
    def test_mock_reply_works_in_dev(self, mock_send):
        mock_send.return_value = {"message_id": "msg-1", "thread_id": "thread-001"}
        r = self.client.post("/mock/vendor-reply", json={
            "thread_id": "thread-001",
            "to_address": "negotiation@example.com",
            "vendor_name": "Netflix",
            "original_amount": 22.99,
            "round_number": 1,
        })
        self.assertEqual(r.status_code, 200)
        mock_send.assert_called_once()

    def test_mock_reply_blocked_in_production(self):
        os.environ["ENVIRONMENT"] = "production"
        # Re-import to pick up new env value
        import importlib
        import src.main as main_mod
        importlib.reload(main_mod)
        client = TestClient(main_mod.app)
        r = client.post("/mock/vendor-reply", json={
            "thread_id": "t", "to_address": "a@b.com",
            "vendor_name": "X", "original_amount": 10.0,
        })
        self.assertEqual(r.status_code, 403)
        # Restore
        os.environ["ENVIRONMENT"] = "development"
        importlib.reload(main_mod)


class TestFullDemoFlow(unittest.TestCase):
    """
    End-to-end integration: negotiate → pubsub wake → escalate → pubsub wake → resolve.
    All external calls mocked.
    """

    def setUp(self):
        from src.main import app
        self.client = TestClient(app)

    @patch("src.agent.agent._analyse_vendor_reply")
    @patch("src.agent.agent.notify_user")
    @patch("src.agent.agent.update_negotiation_state")
    @patch("src.agent.agent.send_negotiation_email")
    @patch("src.agent.agent.read_vendor_reply")
    @patch("src.agent.agent.get_negotiation_by_thread")
    def test_round1_escalate_then_resolve(
        self,
        mock_get_by_thread,
        mock_read_reply,
        mock_send_email,
        mock_update_state,
        mock_notify,
        mock_analyse,
    ):
        from src.agent.negotiation_state import NegotiationRecord, NegotiationState

        # Negotiation is in WAITING state after first email
        record = NegotiationRecord(
            id="neg-001", user_id="user-1",
            vendor_name="Netflix", original_amount=22.99,
            state=NegotiationState.WAITING,
            thread_id="thread-001",
            vendor_email="mock-vendor@example.com",
            round_count=0,  # pre-first-reply; resume_negotiation increments to 1
        )
        mock_get_by_thread.return_value = record
        mock_read_reply.return_value = "We cannot offer a discount at this time."
        mock_send_email.return_value = {"thread_id": "thread-001", "message_id": "msg-2"}
        mock_update_state.return_value = {}
        mock_notify.return_value = {"sid": "SM123", "status": "queued"}
        # Round 1: escalate
        mock_analyse.return_value = ("escalate", None)

        from src.agent.agent import resume_negotiation
        result = resume_negotiation("thread-001")
        self.assertEqual(result["status"], "escalated")

        # Round 2: vendor offers discount — agent accepts
        record.round_count = 2
        mock_analyse.return_value = ("accept", 18.39)  # ~20% off

        result = resume_negotiation("thread-001")
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["outcome"], "success")
        mock_notify.assert_called_once()


if __name__ == "__main__":
    unittest.main()
