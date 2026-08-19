"""
Unit tests for NegotiationRecord and state machine transitions.
No GCP dependencies — pure Python.
"""

import unittest

from src.agent.negotiation_state import (
    NegotiationRecord,
    NegotiationState,
    validate_transition,
)


class TestStateTransitions(unittest.TestCase):

    def test_valid_transitions(self):
        valid_paths = [
            (NegotiationState.PENDING, NegotiationState.SENT),
            (NegotiationState.SENT, NegotiationState.WAITING),
            (NegotiationState.WAITING, NegotiationState.COUNTERED),
            (NegotiationState.WAITING, NegotiationState.TIMED_OUT),
            (NegotiationState.COUNTERED, NegotiationState.RESOLVED),
            (NegotiationState.COUNTERED, NegotiationState.WAITING),
        ]
        for current, next_state in valid_paths:
            with self.subTest(f"{current} -> {next_state}"):
                validate_transition(current, next_state)  # should not raise

    def test_invalid_transitions(self):
        invalid_paths = [
            (NegotiationState.PENDING, NegotiationState.RESOLVED),
            (NegotiationState.RESOLVED, NegotiationState.PENDING),
            (NegotiationState.SENT, NegotiationState.RESOLVED),
            (NegotiationState.WAITING, NegotiationState.SENT),
        ]
        for current, next_state in invalid_paths:
            with self.subTest(f"{current} -> {next_state}"):
                with self.assertRaises(ValueError):
                    validate_transition(current, next_state)

    def test_resolved_is_terminal(self):
        with self.assertRaises(ValueError):
            validate_transition(NegotiationState.RESOLVED, NegotiationState.WAITING)


class TestNegotiationRecord(unittest.TestCase):

    def _make_record(self) -> NegotiationRecord:
        return NegotiationRecord(
            id="test-123",
            user_id="user-456",
            vendor_name="Netflix",
            original_amount=22.99,
        )

    def test_initial_state(self):
        record = self._make_record()
        self.assertEqual(record.state, NegotiationState.PENDING)
        self.assertIsNone(record.current_offer)
        self.assertEqual(record.history, [])

    def test_add_history(self):
        record = self._make_record()
        record.add_history("agent", "First email sent")
        self.assertEqual(len(record.history), 1)
        self.assertEqual(record.history[0].actor, "agent")
        self.assertIn("First email", record.history[0].message_summary)

    def test_to_dict_roundtrip(self):
        record = self._make_record()
        record.add_history("system", "Test event")
        d = record.to_dict()

        self.assertEqual(d["id"], "test-123")
        self.assertEqual(d["vendor_name"], "Netflix")
        self.assertAlmostEqual(d["original_amount"], 22.99)
        self.assertEqual(d["state"], "pending")
        self.assertEqual(len(d["history"]), 1)

    def test_to_dict_history_entry_shape(self):
        record = self._make_record()
        record.add_history("vendor", "Vendor said no")
        entry = record.to_dict()["history"][0]
        self.assertIn("timestamp", entry)
        self.assertIn("actor", entry)
        self.assertIn("message_summary", entry)


if __name__ == "__main__":
    unittest.main()
