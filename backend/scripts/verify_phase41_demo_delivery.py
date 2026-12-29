"""Verify delivery of the marked demo reply in the owner's test sender inbox."""
from email.utils import getaddresses, parseaddr
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

from dotenv import load_dotenv
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SENDER = os.getenv("TRIAX_PHASE41_TEST_SENDER", "").strip().lower()
INBOX = os.getenv("TRIAX_PHASE41_TEST_INBOX", "").strip().lower()
SUBJECT = "Triax Phase 41 Live Demo"


def main():
    if not SENDER or not INBOX or SENDER == INBOX:
        raise RuntimeError("Distinct test accounts are required")
    load_dotenv(ROOT / ".env")
    from integrations.gmail.adapter import GmailAdapter
    result_dir = ROOT / "evals/results/phase41-live-email-demo"
    record = json.loads((result_dir / "cases/demo.json").read_text(encoding="utf-8"))
    draft = str(record.get("assembled_reply") or "").strip()
    if not draft or not (result_dir / "send-attempted").exists():
        raise RuntimeError("No approved demo send is recorded")
    config = {"installed": {"client_id": os.environ["GOOGLE_CLIENT_ID"],
        "client_secret": os.environ["GOOGLE_CLIENT_SECRET"], "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token", "redirect_uris": ["http://localhost"]}}
    flow = InstalledAppFlow.from_client_config(config, scopes=["https://www.googleapis.com/auth/gmail.readonly"])
    print("Opening Google consent. Choose the authorized test sender inbox.", flush=True)
    credentials = flow.run_local_server(port=8080, timeout_seconds=300, open_browser=True,
                                        authorization_prompt_message=None, prompt="consent")
    service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
    if str(service.users().getProfile(userId="me").execute().get("emailAddress") or "").lower() != SENDER:
        raise RuntimeError("Authorized account does not match the test sender")
    found = service.users().messages().list(userId="me", q=f'from:{INBOX} to:{SENDER} subject:"{SUBJECT}"', maxResults=10).execute()
    if found.get("nextPageToken"):
        raise RuntimeError("Demo search is ambiguous")
    matches = []
    for item in found.get("messages") or []:
        meta = service.users().messages().get(userId="me", id=item["id"], format="metadata",
                                              metadataHeaders=["From", "To", "Subject"]).execute()
        headers = {str(h.get("name") or "").lower(): str(h.get("value") or "")
                   for h in (meta.get("payload") or {}).get("headers") or []}
        recipients = {address.lower() for _, address in getaddresses([headers.get("to", "")])}
        if (parseaddr(headers.get("from", ""))[1].lower() == INBOX and SENDER in recipients and
                headers.get("subject", "").strip().lower() == ("re: " + SUBJECT).lower()):
            matches.append(item["id"])
    verified = 0
    for message_id in matches:
        raw = service.users().messages().get(userId="me", id=message_id, format="full").execute()
        ticket = GmailAdapter(uuid4()).parse_inbound(raw)
        verified += ticket.body.strip() == draft
    result = {"matching_replies": len(matches), "exact_draft_matches": verified}
    (result_dir / "delivery-verification.json").write_text(json.dumps(result), encoding="utf-8")
    print(json.dumps(result), flush=True)
    return 0 if len(matches) == verified == 1 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print("Demo delivery verification failed:", type(exc).__name__, flush=True)
        raise SystemExit(1) from None
