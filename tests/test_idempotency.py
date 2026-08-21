"""
Tests for Pub/Sub idempotency and watchdog.
All Firestore calls mocked — no GCP dependency.
"""

import os
import unittest
from unittest.mock import MagicMock, patch, call
from datetime import datetime, timedelta

# env already set in conftest.py


class TestIdempotency(unittest.TestCase):

    @patch("src.pubsub.idempotency._client")
    def test_is_already_processed_true(self, mock_client):
        doc = MagicMock()
        doc.exists = True
        mock_client.return_value.collection.return_value.document.return_value.get.return_value = doc

        from src.pubsub.idempotency import is_already_processed
        self.assertTrue(is_already_processed("msg-abc"))

    @patch("src.pubsub.idempotency._client")
    def test_is_already_processed_false(self, mock_client):
        doc = MagicMock()
        doc.exists = False
        mock_client.return_value.collection.return_value.document.return_value.get.return_value = doc

        from src.pubsub.idempotency import is_already_processed
        self.assertFalse(is_already_processed("msg-new"))

    @patch("src.pubsub.idempotency._client")
    def test_mark_processed_writes_doc(self, mock_client):
        from src.pubsub.idempotency import mark_processed
        mark_processed("msg-xyz")

        mock_client.return_value.collection.return_value.document.assert_called_with("msg-xyz")
        mock_client.return_value.collection.return_value.document.return_value.set.assert_called_once()
        written = mock_client.return_value.collection.return_value.document.return_value.set.call_args[0][0]
        self.assertEqual(written["message_id"], "msg-xyz")
        self.assertIn("processed_at", written)
        self.assertIn("expires_at", written)

    @patch("src.pubsub.idempotency._client")
    def test_purge_expired_deletes_old_docs(self, mock_client):
        doc1 = MagicMock()
        doc2 = MagicMock()
        mock_query = MagicMock()
        mock_query.stream.return_value = [doc1, doc2]
        # purge_expired uses .where().limit() — single where call
        mock_client.return_value.collection.return_value.where.return_value.limit.return_value = mock_query
        mock_batch = MagicMock()
        mock_client.return_value.batch.return_value = mock_batch

        from src.pubsub.idempotency import purge_expired
        count = purge_expired()

        self.assertEqual(count, 2)
        self.assertEqual(mock_batch.delete.call_count, 2)
        mock_batch.commit.assert_called_once()

    @patch("src.pubsub.idempotency._client")
    def test_purge_expired_no_docs(self, mock_client):
        mock_query = MagicMock()
        mock_query.stream.return_value = []
        mock_client.return_value.collection.return_value.where.return_value.where.return_value.limit.return_value = mock_query
        mock_batch = MagicMock()
        mock_client.return_value.batch.return_value = mock_batch

        from src.pubsub.idempotency import purge_expired
        count = purge_expired()

        self.assertEqual(count, 0)
        mock_batch.commit.assert_not_called()


class TestPubSubDeduplification(unittest.TestCase):
    """Verify the gmail_watch_handler skips duplicate message IDs."""

    def _make_payload(self, message_id: str = "msg-001") -> dict:
        import base64, json
        notification = json.dumps({"emailAddress": "n@example.com", "historyId": 999})
        encoded = base64.urlsafe_b64encode(notification.encode()).decode()
        return {
            "message": {
                "data": encoded,
                "messageId": message_id,
                "publishTime": "2026-01-01T00:00:00Z",
            },
            "subscription": "projects/test/subscriptions/sub",
        }

    @patch("src.pubsub.gmail_watch_handler._get_new_reply_threads", return_value=[])
    @patch("src.pubsub.gmail_watch_handler._get_idempotency")
    def test_duplicate_message_skipped(self, mock_dedup_fn, mock_threads):
        mock_is_processed = MagicMock(return_value=True)
        mock_mark = MagicMock()
        mock_dedup_fn.return_value = (mock_is_processed, mock_mark)

        from src.pubsub.gmail_watch_handler import handle_pubsub_push
        result = handle_pubsub_push(self._make_payload("msg-dup"))

        self.assertEqual(result["status"], "ignored")
        self.assertEqual(result["reason"], "duplicate")
        mock_threads.assert_not_called()

    @patch("src.pubsub.gmail_watch_handler.resume_negotiation")
    @patch("src.pubsub.gmail_watch_handler._get_new_reply_threads", return_value=["thread-001"])
    @patch("src.pubsub.gmail_watch_handler._get_idempotency")
    def test_new_message_marked_after_processing(self, mock_dedup_fn, mock_threads, mock_resume):
        mock_is_processed = MagicMock(return_value=False)
        mock_mark = MagicMock()
        mock_dedup_fn.return_value = (mock_is_processed, mock_mark)
        mock_resume.return_value = {"status": "escalated", "negotiation_id": "neg-1"}

        from src.pubsub.gmail_watch_handler import handle_pubsub_push
        result = handle_pubsub_push(self._make_payload("msg-new"))

        self.assertEqual(result["status"], "processed")
        # mark_processed is called after threads are handled
        mock_mark.assert_called_once_with("msg-new")

    @patch("src.pubsub.gmail_watch_handler._get_new_reply_threads", return_value=[])
    @patch("src.pubsub.gmail_watch_handler._get_idempotency", side_effect=Exception("Firestore down"))
    def test_dedup_unavailable_does_not_block_processing(self, mock_dedup_fn, mock_threads):
        from src.pubsub.gmail_watch_handler import handle_pubsub_push
        result = handle_pubsub_push(self._make_payload("msg-001"))
        # Dedup failure should not block processing — we continue without it.
        # With no new reply threads the status is "ignored/no_new_replies", NOT "ignored/duplicate".
        self.assertNotEqual(result.get("reason"), "duplicate")


class TestWatchdog(unittest.TestCase):

    @patch("src.pubsub.watchdog.notify_user")
    @patch("src.pubsub.watchdog.update_negotiation_state")
    @patch("src.pubsub.watchdog._firestore_client")
    def test_times_out_stale_negotiations(self, mock_db, mock_update, mock_notify):
        stale_doc = MagicMock()
        stale_doc.to_dict.return_value = {
            "id": "neg-stale-001",
            "user_id": "user-1",
            "vendor_name": "Netflix",
            "original_amount": 22.99,
            "state": "waiting",
            "updated_at": "2020-01-01T00:00:00",
        }

        # watchdog does: .where("state","==",x).where("updated_at","<",cutoff)
        # First state ("waiting") → stale_doc; second state ("sent") → empty
        chained_with_docs = MagicMock()
        chained_with_docs.stream.return_value = [stale_doc]
        chained_empty = MagicMock()
        chained_empty.stream.return_value = []

        first_where = MagicMock()
        first_where.where.return_value = chained_with_docs   # "waiting" path

        second_where = MagicMock()
        second_where.where.return_value = chained_empty      # "sent" path

        mock_db.return_value.collection.return_value.where.side_effect = [
            first_where, second_where
        ]

        mock_update.return_value = {}
        mock_notify.return_value = {"sid": "SM1", "status": "queued"}

        from src.pubsub.watchdog import run_watchdog
        result = run_watchdog()

        self.assertIn("timed_out_count", result)
        self.assertEqual(result["timed_out_count"], 1)
        # update called twice per negotiation: timed_out + resolved
        self.assertEqual(mock_update.call_count, 2)
        mock_notify.assert_called_once()

    @patch("src.pubsub.watchdog._firestore_client")
    def test_no_stale_negotiations(self, mock_db):
        empty_stream = MagicMock()
        empty_stream.stream.return_value = []
        mock_db.return_value.collection.return_value.where.return_value.where.return_value = empty_stream

        from src.pubsub.watchdog import run_watchdog
        result = run_watchdog()

        self.assertEqual(result["timed_out_count"], 0)
        self.assertEqual(result["error_count"], 0)

    @patch("src.pubsub.watchdog.notify_user")
    @patch("src.pubsub.watchdog.update_negotiation_state", side_effect=ValueError("bad transition"))
    @patch("src.pubsub.watchdog._firestore_client")
    def test_error_per_negotiation_does_not_crash_watchdog(self, mock_db, mock_update, mock_notify):
        stale_doc = MagicMock()
        stale_doc.to_dict.return_value = {
            "id": "neg-bad", "user_id": "u", "vendor_name": "X",
            "original_amount": 10.0, "state": "waiting", "updated_at": "2020-01-01",
        }

        first_where = MagicMock()
        first_where.where.return_value = MagicMock(stream=lambda: iter([stale_doc]))

        second_where = MagicMock()
        second_where.where.return_value = MagicMock(stream=lambda: iter([]))

        mock_db.return_value.collection.return_value.where.side_effect = [
            first_where, second_where,
        ]

        from src.pubsub.watchdog import run_watchdog
        result = run_watchdog()

        # Watchdog catches per-negotiation errors and continues
        self.assertEqual(result["error_count"], 1)
        self.assertIn("neg-bad", result["errors"])


class TestWatchdogEndpoint(unittest.TestCase):

    def setUp(self):
        from src.main import app
        from fastapi.testclient import TestClient
        self.client = TestClient(app)

    @patch("src.main.run_watchdog", return_value={"timed_out_count": 0, "error_count": 0})
    def test_watchdog_endpoint_returns_200(self, mock_watchdog):
        r = self.client.post("/watchdog")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["timed_out_count"], 0)

    @patch("src.main.run_watchdog", side_effect=Exception("DB down"))
    def test_watchdog_endpoint_500_on_error(self, mock_watchdog):
        r = self.client.post("/watchdog")
        self.assertEqual(r.status_code, 500)


if __name__ == "__main__":
    unittest.main()
