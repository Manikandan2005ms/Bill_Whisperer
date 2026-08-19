"""
Integration-style tests for the mock vendor demo flow.
Mocks Gmail, Firestore, and Vertex AI — no real GCP calls.
"""

import base64
import json
import os
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("GCP_PROJECT_ID", "test-project")
os.environ.setdefault("VERTEX_AI_LOCATION", "us-central1")
os.environ.setdefault("GEMINI_MODEL", "gemini-1.5-pro")
os.environ.setdefault("GMAIL_SENDER_ADDRESS", "test@example.com")
os.environ.setdefault("GMAIL_REFRESH_TOKEN", "fake-token")
os.environ.setdefault("GMAIL_CLIENT_ID", "fake-id")
os.environ.setdefault("GMAIL_CLIENT_SECRET", "fake-secret")
os.environ.setdefault("TWILIO_ACCOUNT_SID", "fake-sid")
os.environ.setdefault("TWILIO_AUTH_TOKEN", "fake-auth")
os.environ.setdefault("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")
os.environ.setdefault("USER_WHATSAPP_NUMBER", "whatsapp:+10000000000")
os.environ.setdefault("MOCK_VENDOR_EMAIL", "mock-vendor@example.com")
os.environ.setdefault("FIRESTORE_DATABASE", "(default)")


from src.pubsub.gmail_watch_handler import handle_pubsub_push


class TestPubSubHandler(unittest.TestCase):

    def _make_pubsub_payload(self, email: str = "test@example.com", history_id: int = 12345) -> dict:
        notification = json.dumps({"emailAddress": email, "historyId": history_id})
        encoded = base64.urlsafe_b64encode(notification.encode()).decode()
        return {
            "message": {
                "data": encoded,
                "messageId": "msg-001",
                "publishTime": "2024-01-01T00:00:00Z",
            },
            "subscription": "projects/test/subscriptions/gmail-push-sub",
        }

    def test_empty_message_ignored(self):
        result = handle_pubsub_push({"message": {}})
        self.assertEqual(result["status"], "ignored")

    def test_no_data_field_ignored(self):
        result = handle_pubsub_push({"message": {"data": ""}})
        self.assertEqual(result["status"], "ignored")

    @patch("src.pubsub.gmail_watch_handler._get_new_reply_threads", return_value=[])
    def test_no_new_replies_ignored(self, mock_threads):
        payload = self._make_pubsub_payload()
        result = handle_pubsub_push(payload)
        self.assertEqual(result["status"], "ignored")
        self.assertEqual(result["reason"], "no_new_replies")

    @patch("src.pubsub.gmail_watch_handler.resume_negotiation")
    @patch("src.pubsub.gmail_watch_handler._get_new_reply_threads", return_value=["thread-abc"])
    def test_resume_called_for_new_reply(self, mock_threads, mock_resume):
        mock_resume.return_value = {"status": "resolved", "negotiation_id": "neg-1"}
        payload = self._make_pubsub_payload()
        result = handle_pubsub_push(payload)
        self.assertEqual(result["status"], "processed")
        mock_resume.assert_called_once_with("thread-abc")

    @patch("src.pubsub.gmail_watch_handler.resume_negotiation", side_effect=KeyError("thread not found"))
    @patch("src.pubsub.gmail_watch_handler._get_new_reply_threads", return_value=["thread-unknown"])
    def test_unknown_thread_silently_ignored(self, mock_threads, mock_resume):
        payload = self._make_pubsub_payload()
        result = handle_pubsub_push(payload)
        # Should still return processed (unknown threads are just skipped)
        self.assertEqual(result["status"], "processed")
        self.assertEqual(result["results"], [])

    def test_malformed_payload_returns_error_not_500(self):
        # Should not raise — return error dict and log it (Pub/Sub always gets 200)
        result = handle_pubsub_push({"message": {"data": "not-valid-base64!!!"}})
        self.assertIn(result["status"], ("error", "ignored"))


if __name__ == "__main__":
    unittest.main()
