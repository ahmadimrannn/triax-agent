"""Authenticated action approval, bound to the stored immutable proposal."""

import hmac
from psycopg.types.json import Jsonb
from psycopg.types.json import Jsonb

from actions.hashing import proposal_hash
from actions.transitions import transition
from tools import db_pool


class ActionApprovalError(ValueError):
    pass


async def approve_action(tenant_id, action_id, user_id) -> dict:
    """Reload the current role and proposal and record one approval atomically."""
    try:
        async with db_pool.get_db_connection() as conn:
            async with conn.transaction():
                async with conn.cursor() as cur:
                    await cur.execute("""SELECT id, role FROM tenant_admins WHERE tenant_id = %s AND id = %s
                                       FOR SHARE""", (tenant_id, user_id))
                    user = await cur.fetchone()
                    if not user or user["role"] not in {"reviewer", "admin", "owner"}:
                        raise ActionApprovalError("Reviewer or administrator access is required")
                    await cur.execute("""SELECT * FROM action_proposals WHERE tenant_id = %s AND id = %s
                                       FOR UPDATE""", (tenant_id, action_id))
                    row = await cur.fetchone()
                    if not row or row["status"] != "proposed":
                        raise ActionApprovalError("Action is unavailable or already decided")
                    calculated = proposal_hash(tenant_id, row["ticket_id"], row["connector"],
                                               row["action_type"], row["params_json"])
                    if not hmac.compare_digest(calculated, row["params_hash"]):
                        raise ActionApprovalError("Action parameters no longer match")
                    await cur.execute("""INSERT INTO action_approvals
                        (tenant_id, proposal_id, approver_user_id, approver_role, hash_seen)
                        VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING proposal_id""",
                        (tenant_id, action_id, user_id, user["role"], calculated))
                    if not await cur.fetchone():
                        raise ActionApprovalError("Action is unavailable or already decided")
                    result = await transition(tenant_id, action_id, "proposed", "approved", str(user_id),
                                              connection=conn)
                    await cur.execute("""INSERT INTO jobs (tenant_id, job_type, idempotency_key, payload, status, max_attempts)
                        SELECT id, 'action_dispatch', %s, %s, 'pending', 1 FROM tenants
                        WHERE id = %s AND status = 'active' ON CONFLICT (tenant_id, idempotency_key) DO NOTHING RETURNING id""",
                        (f"action-dispatch:{action_id}", Jsonb({"action_id": str(action_id)}), tenant_id))
                    if not await cur.fetchone():
                        raise ActionApprovalError("Action dispatch is unavailable")
                    await cur.execute("""INSERT INTO jobs (tenant_id, job_type, idempotency_key, payload, status, max_attempts)
                        SELECT id, 'action_dispatch', %s, %s, 'pending', 1 FROM tenants
                        WHERE id = %s AND status = 'active' ON CONFLICT (tenant_id, idempotency_key) DO NOTHING
                        RETURNING id""", (f"action-dispatch:{action_id}", Jsonb({"action_id": str(action_id)}), tenant_id))
                    if not await cur.fetchone():
                        raise ActionApprovalError("Action dispatch is unavailable")
                    return {"id": result["id"], "status": result["status"]}
    except ActionApprovalError:
        raise
    except ValueError as exc:
        raise ActionApprovalError(str(exc)) from exc


async def claim_action(tenant_id, action_id, worker_id: str) -> dict:
    """Re-verify ownership and balance, then atomically consume approval and a daily slot."""
    if not worker_id:
        raise ActionApprovalError("Worker identity is required")
    try:
        return await transition(tenant_id, action_id, "approved", "executing", worker_id)
    except ValueError as exc:
        raise ActionApprovalError(str(exc)) from exc


async def reject_action(tenant_id, action_id, user_id) -> dict:
    from actions.execution import enqueue_resume
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute("SELECT role FROM tenant_admins WHERE tenant_id = %s AND id = %s FOR SHARE", (tenant_id, user_id))
        user = await cur.fetchone()
        if not user or user["role"] not in {"reviewer", "admin", "owner"}:
            raise ActionApprovalError("Reviewer or administrator access is required")
        try:
            result = await transition(tenant_id, action_id, "proposed", "rejected", str(user_id), connection=conn)
        except ValueError as exc:
            raise ActionApprovalError(str(exc)) from exc
        await enqueue_resume(cur, tenant_id, action_id, "rejected")
        return {"id": result["id"], "status": result["status"]}
