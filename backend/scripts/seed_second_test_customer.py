"""Create one labeled merge-test customer only in the configured dev-tenant."""
import argparse
import asyncio
import os
import sys
from pathlib import Path
from uuid import UUID, uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dotenv import load_dotenv
from identity.customers import create_customer
from tools import db_pool
from tools.db_pool import init_db_pool, close_db_pool


async def seed(slug):
    configured_id = UUID(os.environ["TENANT_ID"])
    await init_db_pool()
    try:
        tenant = await db_pool.fetch_one("SELECT id, slug FROM tenants WHERE slug = %s AND status = 'active'", (slug,))
        if not tenant or tenant["slug"] != "dev-tenant" or tenant["id"] != configured_id:
            raise RuntimeError("Tenant must be the active dev-tenant matching configured TENANT_ID")
        email = f"phase35-merge-{uuid4().hex}@example.invalid"
        name = "Phase 35 merge test customer"
        customer_id = await create_customer(tenant["id"], name, "email", email)
        print(f"Created customer {customer_id} in {slug}: {name}, {email}")
    finally:
        await close_db_pool()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", required=True, choices=["dev-tenant"])
    args = parser.parse_args()
    load_dotenv()
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(seed(args.tenant))


if __name__ == "__main__":
    main()
