"""Create an empty Gmail label dedicated to the owner's controlled test."""
import os
from pathlib import Path

from dotenv import load_dotenv
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

ROOT = Path(__file__).resolve().parents[1]
INBOX = os.getenv("TRIAX_PHASE41_TEST_INBOX", "").strip().lower()
LABEL = "triax-phase41-controlled-test-20261229"


def main():
    if not INBOX:
        raise RuntimeError("A test inbox is required")
    load_dotenv(ROOT / ".env")
    config = {"installed": {"client_id": os.environ["GOOGLE_CLIENT_ID"],
        "client_secret": os.environ["GOOGLE_CLIENT_SECRET"], "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token", "redirect_uris": ["http://localhost"]}}
    flow = InstalledAppFlow.from_client_config(config, scopes=["https://www.googleapis.com/auth/gmail.readonly",
                                                               "https://www.googleapis.com/auth/gmail.labels"])
    print("Opening Google consent. Choose the authorized test inbox.", flush=True)
    credentials = flow.run_local_server(port=8080, timeout_seconds=300, open_browser=True,
                                        authorization_prompt_message=None, prompt="consent")
    service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
    if str(service.users().getProfile(userId="me").execute().get("emailAddress") or "").lower() != INBOX:
        raise RuntimeError("Authorized account does not match the test inbox")
    labels = service.users().labels().list(userId="me").execute().get("labels") or []
    matches = [label for label in labels if str(label.get("name") or "").lower() == LABEL]
    if len(matches) > 1:
        raise RuntimeError("Test label is ambiguous")
    if matches:
        label = service.users().labels().get(userId="me", id=matches[0]["id"]).execute()
        if label.get("messagesTotal") != 0:
            raise RuntimeError("The test label is not empty")
        print("An empty dedicated test label already exists.", flush=True)
        return
    label = service.users().labels().create(userId="me", body={"name": LABEL,
        "labelListVisibility": "labelShow", "messageListVisibility": "show"}).execute(num_retries=0)
    if label.get("name") != LABEL:
        raise RuntimeError("The test label creation returned an unexpected result")
    print("Empty dedicated test label created.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Test label setup stopped:", type(exc).__name__, flush=True)
        raise SystemExit(1) from None
