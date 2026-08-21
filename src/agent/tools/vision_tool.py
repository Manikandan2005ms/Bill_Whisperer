"""
Tool: extract_bill
Calls Gemini 1.5 Pro vision to extract vendor, amount, and billing terms
from a bill image (base64) or plain text description.
"""

import base64
import binascii
import os
import json
import re
from typing import Optional

import vertexai
from vertexai.generative_models import GenerativeModel, Part, Image

from src.utils.retry import with_retry


_EXTRACTION_PROMPT = """
You are a billing extraction assistant. Extract the following fields from the
provided bill image or text:

- vendor_name: The company name (e.g. "Netflix", "AT&T", "Comcast")
- amount: The total amount due as a number (no currency symbols)
- billing_terms: A short description — monthly/annual subscription, contract
  end date if visible, any cancellation fee mentioned
- vendor_support_email: The customer support or billing email if visible;
  null if not found
- currency: ISO currency code (default "USD" if not shown)

Respond ONLY with a valid JSON object matching this schema:
{
  "vendor_name": string,
  "amount": number,
  "billing_terms": string,
  "vendor_support_email": string | null,
  "currency": string
}
"""


def _init_vertex() -> None:
    project = os.environ["GCP_PROJECT_ID"]
    location = os.environ.get("VERTEX_AI_LOCATION", "us-central1")
    vertexai.init(project=project, location=location)


def extract_bill(image_base64: Optional[str] = None, text: Optional[str] = None) -> dict:
    """
    Extract vendor, amount, and billing terms from a bill.

    Args:
        image_base64: Base64-encoded image bytes (JPEG or PNG).
        text: Raw text of a bill or renewal email (used when no image).

    Returns:
        dict with keys: vendor_name, amount, billing_terms,
                        vendor_support_email, currency
    """
    if not image_base64 and not text:
        raise ValueError("Provide either image_base64 or text")

    # Validate base64 before sending to Gemini — bad encoding is a user error,
    # not a transient API error, so we surface it immediately.
    if image_base64:
        try:
            image_bytes = base64.b64decode(image_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValueError(
                "Image could not be decoded. Please send a valid JPEG or PNG image "
                "encoded as base64."
            ) from exc
        if len(image_bytes) < 100:
            raise ValueError(
                "Image is too small to be a real bill photo. "
                "Please send a clearer, full-resolution image."
            )
    else:
        image_bytes = None

    _init_vertex()
    return _call_gemini(image_bytes=image_bytes, text=text)


@with_retry(max_attempts=3, base_delay=2.0)
def _call_gemini(image_bytes: Optional[bytes], text: Optional[str]) -> dict:
    """Inner function so the retry decorator only wraps the Gemini API call."""
    model_name = os.environ.get("GEMINI_MODEL", "gemini-1.5-pro")
    model = GenerativeModel(model_name)

    parts: list = [_EXTRACTION_PROMPT]
    if image_bytes:
        parts.append(Part.from_data(data=image_bytes, mime_type="image/jpeg"))
    else:
        parts.append(f"\n\nBill text:\n{text}")

    response = model.generate_content(parts)
    raw = response.text.strip()

    # Strip markdown code fences if present
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)

    try:
        result = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Gemini returned non-JSON output. This usually means the image is "
            f"not a recognisable bill. Raw response snippet: {raw[:200]!r}"
        ) from exc

    required = {"vendor_name", "amount", "billing_terms"}
    missing = required - set(result.keys())
    if missing:
        raise ValueError(
            f"Gemini extraction missing required fields: {missing}. "
            f"Try uploading a clearer bill image."
        )

    result.setdefault("vendor_support_email", None)
    result.setdefault("currency", "USD")

    try:
        result["amount"] = float(result["amount"])
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Could not parse bill amount {result.get('amount')!r} as a number."
        ) from exc

    return result
