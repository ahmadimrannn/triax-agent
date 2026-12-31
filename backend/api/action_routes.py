"""Authenticated dashboard action approvals."""

import os
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Literal
from actions.approval import ActionApprovalError, approve_action, reject_action
from utils.auth import AuthenticatedAdmin, get_current_admin, get_current_action_reviewer
from tools import db_pool

router = APIRouter(prefix="/actions")


class RoleRequest(BaseModel):
    role: Literal["reviewer", "admin"]


class KillSwitchRequest(BaseModel):
    enabled: bool


@router.put("/kill-switch")
async def set_kill_switch(body: KillSwitchRequest, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    from actions.transitions import transition
    from actions.execution import enqueue_resume, _enqueue_recheck
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"action-switch:{admin.tenant_id}",))
        await cur.execute("SELECT role FROM tenant_admins WHERE tenant_id = %s AND id = %s FOR SHARE",
                          (admin.tenant_id, admin.admin_id))
        actor = await cur.fetchone()
        if not actor or actor["role"] not in {"admin", "owner"}:
            raise HTTPException(status_code=403, detail="Administrator access is required")
        await cur.execute("UPDATE tenants SET actions_enabled = %s WHERE id = %s RETURNING id",
                          (not body.enabled, admin.tenant_id))
        if not await cur.fetchone():
            raise HTTPException(status_code=404, detail="Tenant not found")
        await cur.execute("INSERT INTO action_control_events (tenant_id, actor, actions_enabled) VALUES (%s,%s,%s)",
                          (admin.tenant_id, str(admin.admin_id), not body.enabled))
        if body.enabled:
            await cur.execute("""SELECT a.id, a.status, EXISTS (SELECT 1 FROM action_events e
                    WHERE e.tenant_id = a.tenant_id AND e.action_id = a.id AND e.event = 'needs_check') AS had_unknown
                FROM action_proposals a WHERE tenant_id = %s
                AND (status = 'approved' OR (status = 'executing' AND provider_attempt_started_at IS NULL))
                ORDER BY id FOR UPDATE OF a""", (admin.tenant_id,))
            for row in await cur.fetchall():
                target = "needs_check" if row["status"] == "executing" and row["had_unknown"] else "blocked_by_kill_switch"
                await transition(admin.tenant_id, row["id"], row["status"], target, str(admin.admin_id),
                                 result={"reason": "kill_switch", "definite_failure": target != "needs_check"}, connection=conn)
                if target == "needs_check":
                    await _enqueue_recheck(cur, admin.tenant_id, row["id"], 1)
                await enqueue_resume(cur, admin.tenant_id, row["id"], target)
    return {"kill_switch_enabled": body.enabled}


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


@router.post("/{action_id}/reject")
async def reject(action_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_action_reviewer)):
    try:
        return await reject_action(admin.tenant_id, action_id, admin.admin_id)
    except ActionApprovalError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("")
async def list_actions(status: str = "", ticket_id: UUID | None = None, admin: AuthenticatedAdmin = Depends(get_current_action_reviewer)):
    allowed = {"", "proposed", "approved", "executing", "succeeded", "failed", "needs_check",
               "rejected", "expired", "blocked_by_kill_switch"}
    if status not in allowed:
        raise HTTPException(status_code=400, detail="Unknown action status")
    rows = await db_pool.fetch_all("""SELECT id, ticket_id, action_type, plain_text, amount_cents, currency,
        status, created_at, expires_at FROM action_proposals WHERE tenant_id = %s AND (%s = '' OR status = %s)
        AND (%s::uuid IS NULL OR ticket_id = %s::uuid)
        ORDER BY created_at DESC, id DESC LIMIT 100""", (admin.tenant_id, status, status, ticket_id, ticket_id))
    return {"actions": rows}


@router.get("/settings")
async def get_action_settings(admin: AuthenticatedAdmin = Depends(get_current_action_reviewer)):
    from actions.registry import REGISTRY
    tenant = await db_pool.fetch_one("SELECT actions_enabled FROM tenants WHERE id = %s", (admin.tenant_id,))
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found")
    policies = await db_pool.fetch_all("""SELECT action_type, enabled, reviewer_cap_cents, max_per_customer_per_day
        FROM action_policies WHERE tenant_id = %s""", (admin.tenant_id,))
    existing = {row["action_type"]: row for row in policies}
    return {"actions_enabled": tenant["actions_enabled"],
        "global_enabled": os.getenv("TRIAX_ACTIONS_ENABLED", "false").lower() == "true",
        "role": admin.role, "hard_ceiling_cents": os.getenv("TRIAX_ACTION_HARD_CEILING_CENTS", "0"),
        "policies": [existing.get(name, {"action_type": name, "enabled": False, "reviewer_cap_cents": 0,
                     "max_per_customer_per_day": 0}) for name in REGISTRY]}


@router.get("/{action_id}")
async def get_action(action_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_action_reviewer)):
    row = await db_pool.fetch_one("""SELECT id, ticket_id, action_type, plain_text, amount_cents, currency,
        params_json, params_hash, status, created_at, expires_at,
        (SELECT state FROM action_slack_messages m WHERE m.tenant_id = a.tenant_id AND m.action_id = a.id) AS slack_delivery
        FROM action_proposals a WHERE tenant_id = %s AND id = %s""", (admin.tenant_id, action_id))
    if not row:
        raise HTTPException(status_code=404, detail="Action not found")
    return row


@router.post("/{action_id}/recheck")
async def recheck(action_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    from actions.execution import recheck_action
    row = await db_pool.fetch_one("SELECT status FROM action_proposals WHERE tenant_id = %s AND id = %s",
                                  (admin.tenant_id, action_id))
    if not row:
        raise HTTPException(status_code=404, detail="Action not found")
    if row["status"] != "needs_check":
        raise HTTPException(status_code=409, detail="Action does not require rechecking")
    await recheck_action(admin.tenant_id, action_id, attempt=4, actor=str(admin.admin_id))
    return await db_pool.fetch_one("SELECT id, status FROM action_proposals WHERE tenant_id = %s AND id = %s",
                                   (admin.tenant_id, action_id))


@router.get("/{action_id}/events")
async def action_events(action_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_action_reviewer)):
    row = await db_pool.fetch_one("SELECT id FROM action_proposals WHERE tenant_id = %s AND id = %s",
                                  (admin.tenant_id, action_id))
    if not row:
        raise HTTPException(status_code=404, detail="Action not found")
    events = await db_pool.fetch_all("""SELECT actor, event, params_hash, params_snapshot, result_summary,
        outside_object_ids, request_id, created_at FROM action_events WHERE tenant_id = %s AND action_id = %s
        ORDER BY id""", (admin.tenant_id, action_id))
    return {"events": events}


@router.post("/{action_id}/mark-failed")
async def mark_failed(action_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    from actions.transitions import transition
    from actions.execution import enqueue_resume
    try:
        async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
            row = await transition(admin.tenant_id, action_id, "needs_check", "failed", str(admin.admin_id),
                                   result={"reason": "admin_marked_failed", "definite_failure": False}, connection=conn)
            await enqueue_resume(cur, admin.tenant_id, action_id, "failed")
        return {"id": row["id"], "status": row["status"]}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{action_id}/retry")
async def retry_same_key(action_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    from actions.execution import recheck_action
    from actions.transitions import transition
    row = await db_pool.fetch_one("SELECT status FROM action_proposals WHERE tenant_id = %s AND id = %s",
                                  (admin.tenant_id, action_id))
    if not row:
        raise HTTPException(status_code=404, detail="Action not found")
    if row["status"] != "needs_check":
        raise HTTPException(status_code=409, detail="Action does not require checking")
    await recheck_action(admin.tenant_id, action_id, attempt=4, actor=str(admin.admin_id))
    current = await db_pool.fetch_one("SELECT id, status FROM action_proposals WHERE tenant_id = %s AND id = %s",
                                      (admin.tenant_id, action_id))
    if current and current["status"] == "succeeded":
        return current
    try:
        row = await transition(admin.tenant_id, action_id, "needs_check", "executing", str(admin.admin_id))
        return {"id": row["id"], "status": row["status"]}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
