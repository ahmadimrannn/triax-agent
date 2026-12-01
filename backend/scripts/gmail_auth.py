import argparse
import asyncio
import os
import sys
from uuid import UUID

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from dotenv import load_dotenv

from integrations.gmail.auth import authorize_gmail_interactive
from tools.db_pool import close_db_pool, init_db_pool

load_dotenv()


async def main() -> None:
    parser = argparse.ArgumentParser(description="Authorize Gmail (read-only) and store encrypted refresh token.")
    parser.add_argument("--tenant-id", default=os.getenv("TENANT_ID"), help="Tenant UUID")
    parser.add_argument("--client-secrets", default=None, help="Path to Google OAuth client_secret.json")
    parser.add_argument("--label", default="support", help="Dedicated Gmail label to read from")
    parser.add_argument("--port", type=int, default=8080, help="Local OAuth callback port")
    args = parser.parse_args()

    if not args.tenant_id:
        raise RuntimeError("Provide --tenant-id or set TENANT_ID in .env")

    await init_db_pool()
    try:
        email = await authorize_gmail_interactive(
            tenant_id=UUID(args.tenant_id),
            client_secrets_path=args.client_secrets,
            label=args.label,
            port=args.port,
        )
        print(f"Gmail OAuth (read-only) authorized for {email} and saved encrypted in integrations.")
    finally:
        await close_db_pool()


if __name__ == "__main__":
    asyncio.run(main())
