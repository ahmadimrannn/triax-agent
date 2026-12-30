"""Tenant lifecycle checks shared by authenticated and background entry points."""
from uuid import UUID
from fastapi import HTTPException
from tools import db_pool

async def is_active_tenant(tenant_id: UUID) -> bool:
    row = await db_pool.fetch_one("SELECT status FROM tenants WHERE id = %s", (tenant_id,))
    return bool(row and row["status"] == "active")

async def require_active_tenant(tenant_id: UUID) -> None:
    if not await is_active_tenant(tenant_id):
        raise HTTPException(status_code=403, detail="Workspace is unavailable.")
