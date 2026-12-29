"""Send the owner's approved isolated-graph demo reply to the test sender."""
import argparse
import base64
from email.message import EmailMessage
from email.utils import getaddresses, parseaddr
import hashlib
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

ROOT = Path(__file__).resolve().parents[1]
INBOX = os.getenv("TRIAX_PHASE41_TEST_INBOX", "").strip().lower()
SENDER = os.getenv("TRIAX_PHASE41_TEST_SENDER", "").strip().lower()
SUBJECT = "Triax Phase 41 Live Demo"


def approved_draft(record, approved_hash):
    draft = str(record.get("assembled_reply") or "")
    state = (record.get("raw_response") or {}).get("state") or {}
    if (not draft or hashlib.sha256(draft.encode()).hexdigest() != approved_hash or
            state.get("identity_level") != "unverified" or (record.get("gate_decision") or {}).get("route") != "human_review" or
            record.get("captured_sends")):
        raise RuntimeError("The approved unverified review draft does not match")
    return draft


def main():
    if not SENDER or not INBOX or SENDER == INBOX:
        raise RuntimeError("Distinct test accounts are required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-hash", required=True)
    args = parser.parse_args()
    result_dir = ROOT / "evals/results/phase41-live-email-demo"
    record = json.loads((result_dir / "cases/demo.json").read_text(encoding="utf-8"))
    draft = approved_draft(record, args.approved_hash)
    marker = result_dir / "send-attempted"
    if marker.exists():
        raise RuntimeError("A demo send was already attempted; reconcile before any retry")
    load_dotenv(ROOT / ".env")
    config = {"installed": {"client_id": os.environ["GOOGLE_CLIENT_ID"],
        "client_secret": os.environ["GOOGLE_CLIENT_SECRET"], "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token", "redirect_uris": ["http://localhost"]}}
    flow = InstalledAppFlow.from_client_config(config, scopes=["https://www.googleapis.com/auth/gmail.readonly",
                                                               "https://www.googleapis.com/auth/gmail.send"])
    print("Opening Google consent. Choose the authorized test inbox.", flush=True)
    credentials = flow.run_local_server(port=8080, timeout_seconds=300, open_browser=True,
                                        authorization_prompt_message=None, prompt="consent")
    service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
    if str(service.users().getProfile(userId="me").execute().get("emailAddress") or "").lower() != INBOX:
        raise RuntimeError("Authorized account does not match the test inbox")
    found = service.users().messages().list(userId="me", q=f'from:{SENDER} to:{INBOX} subject:"{SUBJECT}"', maxResults=10).execute()
    if found.get("nextPageToken"):
        raise RuntimeError("Demo search is ambiguous")
    candidates = []
    for item in found.get("messages") or []:
        raw = service.users().messages().get(userId="me", id=item["id"], format="metadata",
            metadataHeaders=["From", "To", "Subject", "Message-ID"]).execute()
        headers = {str(h.get("name") or "").lower(): str(h.get("value") or "")
                   for h in (raw.get("payload") or {}).get("headers") or []}
        to = {address.lower() for _, address in getaddresses([headers.get("to", "")])}
        if (parseaddr(headers.get("from", ""))[1].lower() == SENDER and INBOX in to and
                headers.get("subject", "").strip() == SUBJECT and headers.get("message-id") and raw.get("threadId")):
            candidates.append((raw["threadId"], headers["message-id"]))
    if len(candidates) != 1:
        raise RuntimeError("Expected exactly one marked demo request")
    thread, message_id = candidates[0]
    reply = EmailMessage()
    reply["From"] = INBOX
    reply["To"] = SENDER
    reply["Subject"] = "Re: " + SUBJECT
    reply["In-Reply-To"] = message_id
    reply["References"] = message_id
    reply.set_content(draft)
    with marker.open("x", encoding="utf-8") as handle:
        handle.write("Send attempted. Do not retry without reconciling delivery.\n")
    encoded = base64.urlsafe_b64encode(reply.as_bytes()).decode("ascii")
    service.users().messages().send(userId="me", body={"raw": encoded, "threadId": thread}).execute(num_retries=0)
    print("Demo reply accepted by Gmail; delivery still needs verification.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Demo reply stopped:", type(exc).__name__, flush=True)
        raise SystemExit(1) from None
