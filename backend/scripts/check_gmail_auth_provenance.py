"""Read Gmail authentication headers without changing the mailbox or stored credentials."""
import argparse
import asyncio
import sys
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dotenv import load_dotenv
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from identity.channel_facts import gmail_facts
from integrations.gmail.adapter import GmailAdapter
from tools.database.integrations import get_integration
from tools.db_pool import close_db_pool, init_db_pool


async def inspect(tenant_id, message_id):
    await init_db_pool()
    try:
        integration = await get_integration(tenant_id, "gmail")
        if not integration:
            raise RuntimeError("Gmail integration not found for tenant")
        data = integration["credentials"]
        creds = Credentials(token=data.get("token"), refresh_token=data.get("refresh_token"),
                            token_uri=data.get("token_uri", "https://oauth2.googleapis.com/token"),
                            client_id=data.get("client_id"), client_secret=data.get("client_secret"),
                            scopes=data.get("scopes"))
        service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        raw = await asyncio.to_thread(lambda: service.users().messages().get(userId="me", id=message_id, format="metadata", metadataHeaders=["From", "Authentication-Results"]).execute())
        headers = (raw.get("payload") or {}).get("headers") or []
        for position, header in enumerate((h for h in headers if str(h.get("name", "")).lower() == "authentication-results"), 1):
            value = str(header.get("value") or "")
            print(f"{position}: authserv-id={value.split(';', 1)[0].strip()} raw={value}")
        print(f"Header heuristic: {asdict(gmail_facts(headers))}")
        print(f"Effective adapter decision: {GmailAdapter(tenant_id).parse_inbound(raw).safety_context['identity_facts']}")
    finally:
        await close_db_pool()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("message_id")
    parser.add_argument("--tenant", required=True, type=UUID)
    args = parser.parse_args()
    load_dotenv()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(inspect(args.tenant, args.message_id))


if __name__ == "__main__":
    main()
