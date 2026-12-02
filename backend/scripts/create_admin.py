import argparse
import asyncio
import os
import sys
from uuid import UUID

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from dotenv import load_dotenv

from tools.database.admins import create_tenant_admin, get_admin_by_email
from tools.db_pool import close_db_pool, init_db_pool

load_dotenv()


async def main() -> None:
    parser = argparse.ArgumentParser(description="Create a tenant admin account for dashboard login.")
    parser.add_argument("--tenant-id", default=os.getenv("TENANT_ID"), required=False)
    parser.add_argument("--email", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--name", default="Tenant Admin")
    args = parser.parse_args()

    if not args.tenant_id:
        raise RuntimeError("Provide --tenant-id or set TENANT_ID in .env")

    await init_db_pool()
    try:
        existing = await get_admin_by_email(args.email)
        if existing:
            print(f"Admin already exists: id={existing['id']} email={existing['email']} tenant_id={existing['tenant_id']}")
            return
        admin_id = await create_tenant_admin(
            tenant_id=UUID(args.tenant_id),
            email=args.email,
            password=args.password,
            name=args.name,
        )
        print(f"Created admin: id={admin_id} email={args.email} tenant_id={args.tenant_id}")
    finally:
        await close_db_pool()


if __name__ == "__main__":
    asyncio.run(main())
