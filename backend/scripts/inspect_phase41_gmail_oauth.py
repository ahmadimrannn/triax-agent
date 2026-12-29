"""Inspect only the owner's two marked Gmail messages without a database read."""
import os
from pathlib import Path
import sys

from dotenv import load_dotenv
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    load_dotenv(ROOT / ".env")
    from scripts.inspect_phase41_gmail import INBOX, inspect_messages
    config = {"installed": {"client_id": os.environ["GOOGLE_CLIENT_ID"],
        "client_secret": os.environ["GOOGLE_CLIENT_SECRET"], "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token", "redirect_uris": ["http://localhost"]}}
    flow = InstalledAppFlow.from_client_config(config, scopes=["https://www.googleapis.com/auth/gmail.readonly"])
    print("Opening Google consent. Choose the authorized test inbox.", flush=True)
    credentials = flow.run_local_server(port=8080, timeout_seconds=300, open_browser=True,
                                        authorization_prompt_message=None, prompt="consent")
    service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
    if str(service.users().getProfile(userId="me").execute().get("emailAddress") or "").lower() != INBOX:
        raise RuntimeError("Authorized account does not match the test inbox")
    inspect_messages(service)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Gmail inspection failed:", type(exc).__name__, flush=True)
        raise SystemExit(1) from None
