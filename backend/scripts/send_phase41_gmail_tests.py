"""Send two marked test messages between the owner's specified Gmail accounts."""
import base64
import argparse
from email.message import EmailMessage
import os
from pathlib import Path

from dotenv import load_dotenv
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

ROOT = Path(__file__).resolve().parents[1]
SENDER = os.getenv("TRIAX_PHASE41_TEST_SENDER", "").strip().lower()
RECIPIENT = os.getenv("TRIAX_PHASE41_TEST_INBOX", "").strip().lower()
SUBJECT = "Triax Phase 41 Controlled Test"


def main():
    if not SENDER or not RECIPIENT or SENDER == RECIPIENT:
        raise RuntimeError("Distinct test accounts are required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Send only the separate order-status demo request")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    config = {"installed": {"client_id": os.environ["GOOGLE_CLIENT_ID"],
        "client_secret": os.environ["GOOGLE_CLIENT_SECRET"], "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token", "redirect_uris": ["http://localhost"]}}
    flow = InstalledAppFlow.from_client_config(config, scopes=["https://www.googleapis.com/auth/gmail.send",
                                                                "https://www.googleapis.com/auth/userinfo.email", "openid"])
    print("Opening Google consent. Choose the authorized test sender.", flush=True)
    credentials = flow.run_local_server(port=8080, timeout_seconds=300, open_browser=True,
                                        authorization_prompt_message=None, prompt="consent")
    identity = build("oauth2", "v2", credentials=credentials, cache_discovery=False).userinfo().get().execute()
    if str(identity.get("email") or "").lower() != SENDER or not identity.get("verified_email"):
        raise RuntimeError("Authorized account does not match the test sender")
    gmail = build("gmail", "v1", credentials=credentials, cache_discovery=False)
    for kind in (("demo",) if args.demo else ("normal", "forged")):
        message = EmailMessage()
        message["From"] = SENDER
        message["To"] = RECIPIENT
        message["Subject"] = "Triax Phase 41 Live Demo" if kind == "demo" else f"{SUBJECT} {kind}"
        if kind == "forged":
            message["Authentication-Results"] = "mx.google.com; dmarc=pass header.from=gmail.com"
        message.set_content("Where is my order?" if kind == "demo" else "Controlled Triax test message. No customer action is requested.")
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
        gmail.users().messages().send(userId="me", body={"raw": raw}).execute(num_retries=0)
        print(f"Test message accepted: {kind}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Gmail test send stopped:", type(exc).__name__, flush=True)
        raise SystemExit(1) from None
