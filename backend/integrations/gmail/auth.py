import asyncio
import os
from pathlib import Path
from typing import Any
from uuid import UUID

from dotenv import load_dotenv
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from tools.database.integrations import get_integration, upsert_integration

load_dotenv()

# Phase 11: read-only + send scopes (re-consent required if upgrading from Phase 9)
GMAIL_READONLY_SCOPE = ["https://www.googleapis.com/auth/gmail.readonly"]
GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
]


def _build_flow(client_secrets_path: str | None = None) -> InstalledAppFlow:
    path = client_secrets_path or os.getenv("GOOGLE_OAUTH_CLIENT_SECRETS")
    if path and Path(path).exists():
        return InstalledAppFlow.from_client_secrets_file(path, scopes=GMAIL_SCOPES)

    client_id = os.getenv("GOOGLE_CLIENT_ID")
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET")
    if client_id and client_secret:
        client_config = {
            "installed": {
                "client_id": client_id,
                "client_secret": client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": ["http://localhost"],
            }
        }
        return InstalledAppFlow.from_client_config(client_config, scopes=GMAIL_SCOPES)

    raise RuntimeError(
        "Google OAuth client credentials not found. Set GOOGLE_OAUTH_CLIENT_SECRETS "
        "to your downloaded client_secret.json path, or set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET."
    )


async def authorize_gmail_interactive(
    tenant_id: UUID,
    client_secrets_path: str | None = None,
    label: str = "support",
    port: int = 8080,
) -> str:
    """
    Run the local OAuth consent flow with gmail.readonly scope and persist
    the encrypted refresh token in the integrations table. Returns the
    authenticated email address.
    """
    flow = _build_flow(client_secrets_path)
    creds = await asyncio.to_thread(
        flow.run_local_server,
        port=port,
        access_type="offline",
        prompt="consent",
    )

    if not creds.refresh_token:
        raise RuntimeError(
            "Google OAuth did not return a refresh_token. "
            "Revoke existing app access in Google Account settings and re-run with prompt='consent'."
        )

    service = await asyncio.to_thread(build, "gmail", "v1", credentials=creds, cache_discovery=False)
    profile = await asyncio.to_thread(service.users().getProfile(userId="me").execute)
    email_address = profile.get("emailAddress", "")

    refresh_payload = {
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "email_address": email_address,
    }

    await upsert_integration(
        tenant_id=tenant_id,
        provider="gmail",
        external_account_id=email_address,
        external_name=email_address,
        access_token=creds.token,
        refresh_token_payload=refresh_payload,
        scopes=list(creds.scopes or GMAIL_SCOPES),
        metadata={"label": label},
        status="active",
    )
    return email_address


async def get_gmail_service(tenant_id: UUID) -> tuple[Any, dict[str, Any]]:
    """
    Build an authenticated Gmail API service from the encrypted refresh token
    stored in the integrations table. Refreshes expired access tokens automatically
    with zero manual login.
    """
    integration = await get_integration(tenant_id, "gmail")
    if not integration:
        raise RuntimeError(f"No Gmail integration found for tenant {tenant_id}. Run gmail_auth first.")

    cred_data = integration["credentials"]
    creds = Credentials(
        token=cred_data.get("token"),
        refresh_token=cred_data.get("refresh_token"),
        token_uri=cred_data.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=cred_data.get("client_id"),
        client_secret=cred_data.get("client_secret"),
        scopes=cred_data.get("scopes", GMAIL_SCOPES),
    )

    if not creds.valid:
        if not creds.refresh_token:
            raise RuntimeError("Stored Gmail credentials are invalid and have no refresh_token.")
        await asyncio.to_thread(creds.refresh, Request())
        refresh_payload = {
            "refresh_token": creds.refresh_token,
            "token_uri": cred_data.get("token_uri", "https://oauth2.googleapis.com/token"),
            "client_id": cred_data.get("client_id"),
            "client_secret": cred_data.get("client_secret"),
            "email_address": integration.get("external_account_id", ""),
        }
        await upsert_integration(
            tenant_id=tenant_id,
            provider="gmail",
            external_account_id=integration["external_account_id"],
            access_token=creds.token,
            refresh_token_payload=refresh_payload,
            scopes=cred_data.get("scopes", GMAIL_SCOPES),
            metadata=integration.get("metadata") or {},
            status=integration.get("status", "active"),
        )

    service = await asyncio.to_thread(build, "gmail", "v1", credentials=creds, cache_discovery=False)
    return service, integration
