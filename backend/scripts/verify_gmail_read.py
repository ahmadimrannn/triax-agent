import argparse
import asyncio
import os
import sys
from uuid import UUID

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from dotenv import load_dotenv

from integrations.gmail.adapter import GmailAdapter
from integrations.gmail.auth import get_gmail_service
from integrations.gmail.client import fetch_unread_messages
from tools.db_pool import close_db_pool, init_db_pool

load_dotenv()


async def main() -> None:
    parser = argparse.ArgumentParser(description="Verify Phase 9: print subject, sender, and plain-text body of 5 unread emails.")
    parser.add_argument("--tenant-id", default=os.getenv("TENANT_ID"), help="Tenant UUID")
    parser.add_argument("--label", default="support", help="Gmail label name")
    parser.add_argument("--limit", type=int, default=5, help="Max messages to print")
    parser.add_argument("--all", action="store_true", help="Include read messages in the label")
    args = parser.parse_args()

    if not args.tenant_id:
        raise RuntimeError("Provide --tenant-id or set TENANT_ID in .env")

    tenant_id = UUID(args.tenant_id)
    await init_db_pool()
    try:
        service, integration = await get_gmail_service(tenant_id)
        label_name = args.label or (integration.get("metadata") or {}).get("label", "support")
        messages = await fetch_unread_messages(
            service,
            label_name=label_name,
            max_results=args.limit,
            unread_only=not args.all,
        )

        adapter = GmailAdapter(tenant_id=tenant_id)
        print(f"Fetched {len(messages)} message(s) from label '{label_name}':\n")
        for idx, raw in enumerate(messages, start=1):
            ticket = adapter.parse_inbound(raw)
            print(f"--- Email {idx} ---")
            print(f"Subject: {ticket.subject}")
            print(f"Sender:  {ticket.sender}")
            print(f"Body:\n{ticket.body}\n")
    finally:
        await close_db_pool()


if __name__ == "__main__":
    asyncio.run(main())
