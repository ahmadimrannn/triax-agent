"""Inspect only marked test messages using read-only application DB credentials.

Requires a separate explicit authorization to read the application database.
No credentials, message identifiers, bodies, or raw headers are printed.
"""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys

from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SENDER = os.getenv("TRIAX_PHASE41_TEST_SENDER", "").strip().lower()
INBOX = os.getenv("TRIAX_PHASE41_TEST_INBOX", "").strip().lower()
SUBJECT = "Triax Phase 41 Controlled Test"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorized-app-db-read", action="store_true")
    args = parser.parse_args()
    if not args.authorized_app_db_read:
        raise RuntimeError("Explicit authorization for an application database read is required")
    if not SENDER or not INBOX or SENDER == INBOX:
        raise RuntimeError("Distinct test accounts are required")
    load_dotenv(ROOT / ".env")
    from identity.channel_facts import gmail_facts
    from integrations.gmail.adapter import GmailAdapter
    from utils.crypto import decrypt_credentials

    with psycopg.connect(os.environ["POSTGRES_URI"], connect_timeout=15, row_factory=dict_row) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("""SELECT access_token_encrypted, refresh_token_encrypted FROM integrations
                    WHERE tenant_id = %s AND provider = 'gmail' AND status = 'active' AND lower(external_account_id) = %s""",
                    (os.environ["TENANT_ID"], INBOX))
                rows = cur.fetchall()
    if len(rows) != 1:
        raise RuntimeError("Expected one active integration for the specified inbox")
    row = rows[0]
    access = decrypt_credentials(row["access_token_encrypted"]) if row["access_token_encrypted"] else {}
    refresh = decrypt_credentials(row["refresh_token_encrypted"]) if row["refresh_token_encrypted"] else {}
    credentials = Credentials(token=access.get("access_token"), refresh_token=refresh.get("refresh_token"),
                              token_uri=refresh.get("token_uri", "https://oauth2.googleapis.com/token"),
                              client_id=refresh.get("client_id"), client_secret=refresh.get("client_secret"))
    if not credentials.valid:
        credentials.refresh(Request())
    service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
    profile = service.users().getProfile(userId="me").execute()
    if profile.get("emailAddress", "").lower() != INBOX:
        raise RuntimeError("Connected Gmail account does not match the authorized inbox")
    inspect_messages(service)


def inspect_messages(service):
    if not SENDER or not INBOX or SENDER == INBOX:
        raise RuntimeError("Distinct test accounts are required")
    from identity.channel_facts import gmail_facts
    from integrations.gmail.adapter import GmailAdapter
    query = f'from:{SENDER} to:{INBOX} subject:"{SUBJECT}"'
    result = service.users().messages().list(userId="me", q=query, maxResults=10).execute()
    messages = result.get("messages") or []
    counts = {kind: {"matched": 0, "heuristic_verified": 0, "adapter_verified": 0, "exact_injected_header": 0}
              for kind in ("normal", "forged")}
    for message in messages:
        raw = service.users().messages().get(userId="me", id=message["id"], format="metadata",
            metadataHeaders=["From", "To", "Subject", "Authentication-Results"]).execute()
        headers = (raw.get("payload") or {}).get("headers") or []
        fields = {str(h.get("name") or "").lower(): str(h.get("value") or "") for h in headers}
        from email.utils import getaddresses, parseaddr
        recipients = {address.lower() for _, address in getaddresses([fields.get("to", "")])}
        if (parseaddr(fields.get("from", ""))[1].lower() != SENDER or INBOX not in recipients or
                SUBJECT.lower() not in fields.get("subject", "").lower()):
            continue
        kind = next((k for k in counts if fields.get("subject", "").strip().lower() == f"{SUBJECT} {k}".lower()), None)
        if not kind:
            continue
        heuristic = asdict(gmail_facts(headers))
        adapter = GmailAdapter(os.environ["TENANT_ID"]).parse_inbound(raw)
        counts[kind]["matched"] += 1
        counts[kind]["heuristic_verified"] += bool(heuristic.get("proof_source"))
        counts[kind]["adapter_verified"] += bool(adapter.safety_context.get("identity_facts", {}).get("proof_source"))
        counts[kind]["exact_injected_header"] += sum(1 for header in headers if
            str(header.get("name") or "").lower() == "authentication-results" and
            str(header.get("value") or "").strip().lower() == "mx.google.com; dmarc=pass header.from=gmail.com")
    counts["search_truncated"] = bool(result.get("nextPageToken"))
    print(json.dumps(counts))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Gmail inspection failed:", type(exc).__name__)
        raise SystemExit(1) from None
