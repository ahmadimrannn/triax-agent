import argparse
import asyncio
import json
import sys

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from dotenv import load_dotenv

from tools.database.tenants import create_tenant, get_tenant_by_slug
from tools.db_pool import close_db_pool, init_db_pool

load_dotenv()


async def main() -> None:
    parser = argparse.ArgumentParser(description="Create a new tenant in the tenants table.")
    parser.add_argument("--name", required=True, help="Human-readable tenant name")
    parser.add_argument("--slug", required=True, help="Unique URL-safe slug")
    parser.add_argument("--config", default="{}", help="Optional JSON string for per-tenant config")
    args = parser.parse_args()

    config = json.loads(args.config)
    await init_db_pool()
    try:
        existing = await get_tenant_by_slug(args.slug)
        if existing:
            print(f"Tenant already exists: id={existing['id']} slug={existing['slug']}")
            return
        tenant_id = await create_tenant(name=args.name, slug=args.slug, config=config)
        print(f"Created tenant: id={tenant_id} name={args.name} slug={args.slug}")
    finally:
        await close_db_pool()


if __name__ == "__main__":
    asyncio.run(main())
