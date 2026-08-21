"""
Error handling tests — bad images, Gemini failures, Firestore retries,
non-fatal WhatsApp, agent error state transitions.
"""

import base64
import os
import time
import unittest
from unittest.mock import MagicMock, patch, call

# env set in conftest.py


class TestVisionToolErrors(unittest.TestCase):

    def test_bad_base64_raises_value_error(self):
        from src.agent.tools.vision_tool import extract_bill
        with self.assertRaises(ValueError) as ctx:
            extract_bill(image_base64="NOT_VALID_BASE64!!!")
        self.assertIn("decoded", str(ctx.exception).lower())

    def test_empty_image_raises_value_error(self):
        from src.agent.tools.vision_tool import extract_bill
        tiny = base64.b64encode(b"x" * 10).decode()  # 10 bytes — too small
        with self.assertRaises(ValueError) as ctx:
            extract_bill(image_base64=tiny)
        self.assertIn("small", str(ctx.exception).lower())

    def test_no_input_raises_value_error(self):
        from src.agent.tools.vision_tool import extract_bill
        with self.assertRaises(ValueError):
            extract_bill()

    @patch("src.agent.tools.vision_tool.vertexai.init")
    @patch("src.agent.tools.vision_tool.GenerativeModel")
    def test_gemini_non_json_raises_value_error(self, MockModel, mock_init):
        MockModel.return_value.generate_content.return_value.text = (
            "I cannot identify a bill in this image."
        )
        from src.agent.tools.vision_tool import extract_bill
        with self.assertRaises(ValueError) as ctx:
            extract_bill(text="some text")
        self.assertIn("non-JSON", str(ctx.exception))

    @patch("src.agent.tools.vision_tool.vertexai.init")
    @patch("src.agent.tools.vision_tool.GenerativeModel")
    def test_gemini_missing_amount_raises_value_error(self, MockModel, mock_init):
        import json
        MockModel.return_value.generate_content.return_value.text = json.dumps({
            "vendor_name": "Netflix",
            "billing_terms": "Monthly",
            # amount missing
        })
        from src.agent.tools.vision_tool import extract_bill
        with self.assertRaises(ValueError) as ctx:
            extract_bill(text="bill text")
        self.assertIn("amount", str(ctx.exception))

    @patch("src.agent.tools.vision_tool.vertexai.init")
    @patch("src.agent.tools.vision_tool.GenerativeModel")
    def test_amount_not_numeric_raises_value_error(self, MockModel, mock_init):
        import json
        MockModel.return_value.generate_content.return_value.text = json.dumps({
            "vendor_name": "Netflix",
            "amount": "twenty-two dollars",
            "billing_terms": "Monthly",
        })
        from src.agent.tools.vision_tool import extract_bill
        with self.assertRaises(ValueError) as ctx:
            extract_bill(text="bill text")
        self.assertIn("parse", str(ctx.exception).lower())


class TestRetryDecorator(unittest.TestCase):

    def test_succeeds_on_first_try(self):
        from src.utils.retry import with_retry
        from google.api_core.exceptions import ServiceUnavailable

        call_count = 0

        @with_retry(max_attempts=3, base_delay=0.01)
        def fn():
            nonlocal call_count
            call_count += 1
            return "ok"

        result = fn()
        self.assertEqual(result, "ok")
        self.assertEqual(call_count, 1)

    def test_retries_on_transient_error(self):
        from src.utils.retry import with_retry
        from google.api_core.exceptions import ServiceUnavailable

        call_count = 0

        @with_retry(max_attempts=3, base_delay=0.01)
        def fn():
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise ServiceUnavailable("retry me")
            return "ok"

        result = fn()
        self.assertEqual(result, "ok")
        self.assertEqual(call_count, 3)

    def test_raises_after_max_attempts(self):
        from src.utils.retry import with_retry
        from google.api_core.exceptions import ServiceUnavailable

        @with_retry(max_attempts=2, base_delay=0.01)
        def always_fails():
            raise ServiceUnavailable("always fails")

        with self.assertRaises(ServiceUnavailable):
            always_fails()

    def test_does_not_retry_value_error(self):
        from src.utils.retry import with_retry

        call_count = 0

        @with_retry(max_attempts=3, base_delay=0.01)
        def fn():
            nonlocal call_count
            call_count += 1
            raise ValueError("programming error — do not retry")

        with self.assertRaises(ValueError):
            fn()
        self.assertEqual(call_count, 1)  # no retries


class TestWhatsAppNonFatal(unittest.TestCase):

    def test_twilio_failure_returns_error_dict_not_exception(self):
        from twilio.base.exceptions import TwilioRestException

        with patch("src.agent.tools.whatsapp_tool.Client") as MockClient:
            MockClient.return_value.messages.create.side_effect = TwilioRestException(
                status=500, uri="/Messages", msg="Twilio down"
            )
            from src.agent.tools.whatsapp_tool import notify_user
            result = notify_user("user-1", "Negotiation complete!")

        self.assertIsNone(result["sid"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("error", result)

    def test_missing_env_var_returns_error_dict(self):
        original = os.environ.pop("TWILIO_ACCOUNT_SID", None)
        try:
            from src.agent.tools.whatsapp_tool import notify_user
            result = notify_user("user-1", "some message")
            self.assertEqual(result["status"], "failed")
        finally:
            if original:
                os.environ["TWILIO_ACCOUNT_SID"] = original


class TestAgentErrorState(unittest.TestCase):

    def test_extraction_failure_surfaces_immediately_no_firestore_record(self):
        with patch("src.agent.agent.extract_bill", side_effect=ValueError("blurry image")):
            with patch("src.agent.agent.create_negotiation") as mock_create:
                from src.agent.agent import start_negotiation
                with self.assertRaises(ValueError) as ctx:
                    start_negotiation(user_id="u1", text="some text")
                self.assertIn("blurry", str(ctx.exception))
                mock_create.assert_not_called()

    @patch("src.agent.agent.update_negotiation_state")
    @patch("src.agent.agent.create_negotiation")
    @patch("src.agent.agent.send_negotiation_email", side_effect=ConnectionError("SMTP down"))
    @patch("src.agent.agent.extract_bill")
    def test_email_failure_sets_error_state(self, mock_extract, mock_send, mock_create, mock_update):
        mock_extract.return_value = {
            "vendor_name": "Netflix", "amount": 22.99,
            "billing_terms": "Monthly",
            "vendor_support_email": "mock-vendor@example.com",
            "currency": "USD",
        }
        mock_create.return_value = None
        mock_update.return_value = {}

        from src.agent.agent import start_negotiation
        with self.assertRaises(RuntimeError):
            start_negotiation(user_id="u1", text="bill text")

        # update_negotiation_state called once with "error" state
        error_calls = [
            c for c in mock_update.call_args_list
            if c.args[1] == "error"
        ]
        self.assertEqual(len(error_calls), 1)

    def test_error_state_is_terminal_in_state_machine(self):
        from src.agent.negotiation_state import NegotiationState, validate_transition
        # ERROR is terminal — nothing can follow it
        for next_state in NegotiationState:
            if next_state == NegotiationState.ERROR:
                continue
            with self.assertRaises(ValueError, msg=f"ERROR → {next_state} should be invalid"):
                validate_transition(NegotiationState.ERROR, next_state)

    def test_error_state_reachable_from_most_states(self):
        from src.agent.negotiation_state import NegotiationState, validate_transition
        reachable_from = [
            NegotiationState.PENDING,
            NegotiationState.SENT,
            NegotiationState.WAITING,
            NegotiationState.COUNTERED,
        ]
        for state in reachable_from:
            with self.subTest(state=state):
                validate_transition(state, NegotiationState.ERROR)  # should not raise


class TestNegotiateEndpointErrors(unittest.TestCase):

    def setUp(self):
        from src.main import app
        from fastapi.testclient import TestClient
        self.client = TestClient(app)

    @patch("src.agent.agent.extract_bill", side_effect=ValueError("blurry image — try again"))
    def test_bad_image_returns_422(self, mock_extract):
        r = self.client.post("/negotiate", json={
            "user_id": "u1",
            "text": "some text",
        })
        self.assertEqual(r.status_code, 422)
        self.assertIn("blurry", r.json()["detail"])

    @patch("src.agent.agent.update_negotiation_state", return_value={})
    @patch("src.agent.agent.create_negotiation", return_value=None)
    @patch("src.agent.agent.send_negotiation_email", side_effect=ConnectionError("network error"))
    @patch("src.agent.agent.extract_bill")
    def test_email_failure_returns_500(self, mock_extract, mock_send, mock_create, mock_update):
        mock_extract.return_value = {
            "vendor_name": "Netflix", "amount": 22.99,
            "billing_terms": "Monthly",
            "vendor_support_email": "mock-vendor@example.com",
            "currency": "USD",
        }
        r = self.client.post("/negotiate", json={"user_id": "u1", "text": "bill"})
        self.assertEqual(r.status_code, 500)


if __name__ == "__main__":
    unittest.main()
