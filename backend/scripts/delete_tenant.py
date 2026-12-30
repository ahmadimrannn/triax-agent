"""Operator deletion command. Stop tenant traffic and workers before use."""
import argparse
import asyncio
import json
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
from tools import db_pool
from services.tenant_deletion import delete_tenant_data

async def run(tenant_id: UUID, confirm_name: str, dry_run: bool, drain_seconds: int):
    await db_pool.init_db_pool()
    try:
        tenant = await db_pool.fetch_one("SELECT name FROM tenants WHERE id=%s", (tenant_id,))
        if not tenant or tenant["name"] != confirm_name:
            raise ValueError("Workspace name does not match or workspace not found")
        return await delete_tenant_data(tenant_id, dry_run=dry_run, drain_seconds=drain_seconds)
    finally:
        await db_pool.close_db_pool()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tenant_id", type=UUID)
    parser.add_argument("--confirm-name", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--drain-seconds", type=int, default=60)
    args = parser.parse_args()
    try:
        print(json.dumps(asyncio.run(run(args.tenant_id, args.confirm_name, args.dry_run, args.drain_seconds)), default=str))
    except Exception as exc:
        print(f"Deletion failed: {type(exc).__name__}", file=sys.stderr)
        raise SystemExit(1) from None

if __name__ == "__main__":
    main()
