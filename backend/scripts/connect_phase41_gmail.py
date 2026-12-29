"""Connect the owner's specified Gmail account after interactive OAuth consent."""
import os
from pathlib import Path
import sys
from uuid import UUID

from dotenv import load_dotenv
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
import psycopg
from psycopg.types.json import Json

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
EXPECTED_EMAIL = os.getenv("TRIAX_PHASE41_TEST_INBOX", "").strip().lower()


def main():
    if not EXPECTED_EMAIL:
        raise RuntimeError("A test inbox is required")
    load_dotenv(ROOT / ".env")
    from integrations.gmail.auth import _build_flow
    from utils.crypto import encrypt_credentials
    tenant = UUID(os.environ["TENANT_ID"])
    flow = _build_flow()
    print("Opening Google consent. Choose the authorized test inbox.", flush=True)
    creds = flow.run_local_server(port=8080, open_browser=True, timeout_seconds=300,
                                  authorization_prompt_message=None, access_type="offline", prompt="consent")
    if not creds.refresh_token:
        raise RuntimeError("Google did not issue a refresh token")
    if not creds.valid:
        creds.refresh(Request())
    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    profile = service.users().getProfile(userId="me").execute()
    if str(profile.get("emailAddress") or "").lower() != EXPECTED_EMAIL:
        raise RuntimeError("The authorized Google account does not match the specified inbox")
    access = encrypt_credentials({"access_token": creds.token})
    refresh = encrypt_credentials({"refresh_token": creds.refresh_token, "token_uri": creds.token_uri,
                                   "client_id": creds.client_id, "client_secret": creds.client_secret,
                                   "email_address": EXPECTED_EMAIL})
    with psycopg.connect(os.environ["POSTGRES_URI"], connect_timeout=15) as conn:
        conn.execute("""INSERT INTO integrations (tenant_id, provider, status, external_account_id, external_name,
            access_token_encrypted, refresh_token_encrypted, scopes, metadata, sync_state)
            VALUES (%s, 'gmail', 'active', %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (tenant_id, provider, external_account_id) DO UPDATE SET status = 'active',
            access_token_encrypted = EXCLUDED.access_token_encrypted, refresh_token_encrypted = EXCLUDED.refresh_token_encrypted,
            scopes = EXCLUDED.scopes, metadata = integrations.metadata || EXCLUDED.metadata, updated_at = now()""",
            (tenant, EXPECTED_EMAIL, EXPECTED_EMAIL, access, refresh, list(creds.scopes or []),
             Json({"label": "triax-phase41-controlled-test-20261229"}), Json({})))
    print("Authorized Gmail integration saved for the configured tenant.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Gmail connection failed:", type(exc).__name__, flush=True)
        raise SystemExit(1) from None
