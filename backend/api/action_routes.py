"""Authenticated dashboard action approvals."""

from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Literal
from actions.approval import ActionApprovalError, approve_action
from utils.auth import AuthenticatedAdmin, get_current_admin, get_current_action_reviewer
from tools import db_pool

router = APIRouter(prefix="/actions")


class RoleRequest(BaseModel):
    role: Literal["reviewer", "admin"]


@router.put("/roles/{user_id}")
async def set_action_role(user_id: UUID, body: RoleRequest,
                          admin: AuthenticatedAdmin = Depends(get_current_admin)):
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute("SELECT id, role FROM tenant_admins WHERE tenant_id = %s AND id = %s FOR UPDATE",
                          (admin.tenant_id, admin.admin_id))
        actor = await cur.fetchone()
        if not actor or actor["role"] not in {"admin", "owner"}:
            raise HTTPException(status_code=403, detail="Administrator access is required")
        if user_id == admin.admin_id:
            raise HTTPException(status_code=409, detail="You cannot change your own role")
        await cur.execute("""UPDATE tenant_admins SET role = %s WHERE tenant_id = %s AND id = %s
                           AND role <> 'owner' RETURNING id, role""", (body.role, admin.tenant_id, user_id))
        user = await cur.fetchone()
        if not user:
            raise HTTPException(status_code=404, detail="User not found or role cannot be changed")
        return user


@router.post("/{action_id}/approve")
async def approve(action_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_action_reviewer)):
    try:
        return await approve_action(admin.tenant_id, action_id, admin.admin_id)
    except ActionApprovalError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/{action_id}")
async def get_action(action_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_action_reviewer)):
    row = await db_pool.fetch_one("""SELECT id, ticket_id, action_type, plain_text, amount_cents, currency,
        params_json, params_hash, status, created_at, expires_at FROM action_proposals
        WHERE tenant_id = %s AND id = %s""", (admin.tenant_id, action_id))
    if not row:
        raise HTTPException(status_code=404, detail="Action not found")
    return row
