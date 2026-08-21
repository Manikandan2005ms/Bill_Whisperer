"""
Unit tests for extract_bill (vision_tool.py).
These tests mock the Vertex AI call so they run without GCP credentials.
"""

import base64
import json
import os
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("GCP_PROJECT_ID", "test-project")
os.environ.setdefault("VERTEX_AI_LOCATION", "us-central1")
os.environ.setdefault("GEMINI_MODEL", "gemini-1.5-pro")

from src.agent.tools.vision_tool import extract_bill


MOCK_EXTRACTION = {
    "vendor_name": "Netflix",
    "amount": 22.99,
    "billing_terms": "Monthly subscription, no contract",
    "vendor_support_email": "support@netflix.com",
    "currency": "USD",
}


def _make_mock_response(data: dict):
    mock = MagicMock()
    mock.text = json.dumps(data)
    return mock


@patch("src.agent.tools.vision_tool.vertexai.init")
@patch("src.agent.tools.vision_tool.GenerativeModel")
class TestExtractBill(unittest.TestCase):

    def test_extract_from_text(self, MockModel, mock_init):
        MockModel.return_value.generate_content.return_value = _make_mock_response(MOCK_EXTRACTION)

        result = extract_bill(text="Netflix bill $22.99 due Jan 1")

        self.assertEqual(result["vendor_name"], "Netflix")
        self.assertAlmostEqual(result["amount"], 22.99)
        self.assertEqual(result["currency"], "USD")
        self.assertIsNotNone(result["billing_terms"])

    def test_extract_from_image(self, MockModel, mock_init):
        MockModel.return_value.generate_content.return_value = _make_mock_response(MOCK_EXTRACTION)

        dummy_image = base64.b64encode(b"fake-image-bytes" * 20).decode()  # >100 bytes
        result = extract_bill(image_base64=dummy_image)

        self.assertEqual(result["vendor_name"], "Netflix")
        self.assertAlmostEqual(result["amount"], 22.99)

    def test_requires_input(self, MockModel, mock_init):
        with self.assertRaises(ValueError):
            extract_bill()

    def test_missing_fields_raises(self, MockModel, mock_init):
        bad_response = {"vendor_name": "Netflix"}  # missing amount and billing_terms
        MockModel.return_value.generate_content.return_value = _make_mock_response(bad_response)

        with self.assertRaises(ValueError):
            extract_bill(text="some text")

    def test_amount_coerced_to_float(self, MockModel, mock_init):
        data = {**MOCK_EXTRACTION, "amount": "22.99"}
        MockModel.return_value.generate_content.return_value = _make_mock_response(data)

        result = extract_bill(text="bill text")
        self.assertIsInstance(result["amount"], float)

    def test_defaults_vendor_email_to_none(self, MockModel, mock_init):
        data = {k: v for k, v in MOCK_EXTRACTION.items() if k != "vendor_support_email"}
        MockModel.return_value.generate_content.return_value = _make_mock_response(data)

        result = extract_bill(text="bill text")
        self.assertIsNone(result["vendor_support_email"])


if __name__ == "__main__":
    unittest.main()
