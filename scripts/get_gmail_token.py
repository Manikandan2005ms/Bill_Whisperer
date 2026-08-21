"""
One-time script to obtain Gmail OAuth refresh token for the negotiation inbox.

Usage:
  python scripts/get_gmail_token.py

Prerequisite: set GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET in your .env, or
export them before running. The printed refresh token goes into Secret Manager
or your local .env as GMAIL_REFRESH_TOKEN.

Never commit the output of this script.
"""

import os
import sys
from pathlib import Path

# Allow running from repo root
sys.path.insert(0, str(Path(__file__).parent.parent))

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.modify",
]


def main():
    client_id = os.environ.get("GMAIL_CLIENT_ID")
    client_secret = os.environ.get("GMAIL_CLIENT_SECRET")

    if not client_id or not client_secret:
        print("ERROR: Set GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET in your environment.")
        sys.exit(1)

    client_config = {
        "installed": {
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uris": ["urn:ietf:wg:oauth:2.0:oob", "http://localhost"],
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
        }
    }

    flow = InstalledAppFlow.from_client_config(client_config, SCOPES)
    creds = flow.run_local_server(port=0)

    print("\n" + "=" * 60)
    print("OAuth tokens obtained. Store these in Secret Manager:")
    print("=" * 60)
    print(f"GMAIL_REFRESH_TOKEN = {creds.refresh_token}")
    print("=" * 60)
    print("\nTo store in Secret Manager:")
    print(f'  echo -n "{creds.refresh_token}" | gcloud secrets create gmail-refresh-token \\')
    print(f"    --data-file=- --project YOUR_PROJECT_ID")
    print("\nNever commit this token to git.\n")


if __name__ == "__main__":
    main()
