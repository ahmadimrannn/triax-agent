"""Single-attempt dispatch and read-only recovery of action outcomes."""

from uuid import UUID, uuid4
import os

from psycopg.types.json import Jsonb
from actions.approval import claim_action
from actions.credentials import get_write_credential
from actions.registry import REGISTRY
from actions.transitions import transition
from connectors.provider_tokens import access_token, restricted_stripe_key
from tools import db_pool


async def _action(tenant_id, action_id):
    return await db_pool.fetch_one("SELECT * FROM action_proposals WHERE tenant_id = %s AND id = %s", (tenant_id, action_id))


async def _connector(tenant_id, kind):
    rows = await db_pool.fetch_all("SELECT id, config FROM connector_configs WHERE tenant_id = %s AND kind = %s AND enabled",
                                   (tenant_id, kind))
    if len(rows) != 1:
        raise ValueError("Connector is unavailable or ambiguous")
    return rows[0]


async def handoff_action(tenant_id, action_id, reason):
    from procedures.storage import _create_handoff
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute("""SELECT r.id, r.ticket_id, r.current_step_id FROM procedure_runs r
            JOIN action_proposals a ON a.tenant_id = r.tenant_id AND a.run_id = r.id AND a.step_id = r.current_step_id
            WHERE a.tenant_id = %s AND a.id = %s AND r.status = 'waiting_approval' FOR UPDATE OF r""",
            (tenant_id, action_id))
        run = await cur.fetchone()
        if not run:
            return
        await cur.execute("""INSERT INTO procedure_run_steps (tenant_id, run_id, seq, step_id, step_type,
            started_at, ended_at, outcome, error) SELECT %s,%s,count(*) + 1,%s,'system',now(),now(),'handed_off',%s
            FROM procedure_run_steps WHERE tenant_id = %s AND run_id = %s HAVING count(*) < 50""",
            (tenant_id, run["id"], run["current_step_id"], reason, tenant_id, run["id"]))
        await _create_handoff(cur, tenant_id, run["id"], run["ticket_id"], None, reason, "Review the action outcome before responding.")
        await cur.execute("UPDATE procedure_runs SET status = 'handed_off', updated_at = now() WHERE tenant_id = %s AND id = %s",
                          (tenant_id, run["id"]))


async def _enqueue_recheck(cur, tenant_id, action_id, attempt, cycle=None):
    if attempt > 4:
        return
    cycle = str(cycle or uuid4())
    await cur.execute("""INSERT INTO jobs (tenant_id, job_type, idempotency_key, payload, status, max_attempts, run_after)
        SELECT id, 'action_recheck', %s, %s, 'pending', 1, now() + (%s * interval '1 second')
        FROM tenants WHERE id = %s AND status = 'active' ON CONFLICT (tenant_id, idempotency_key) DO NOTHING""",
        (f"action-recheck:{action_id}:{cycle}:{attempt}",
         Jsonb({"action_id": str(action_id), "attempt": attempt, "cycle": cycle}),
         attempt * 60, tenant_id))


async def enqueue_resume(cur, tenant_id, action_id, outcome):
    await cur.execute("""INSERT INTO jobs (tenant_id, job_type, idempotency_key, payload, status, max_attempts)
        SELECT id, 'action_resume', %s, %s, 'pending', 1 FROM tenants
        WHERE id = %s AND status = 'active' ON CONFLICT (tenant_id, idempotency_key) DO NOTHING""",
        (f"action-resume:{action_id}:{outcome}", Jsonb({"action_id": str(action_id)}), tenant_id))


async def _finish(tenant_id, action_id, expected, outcome, *, result=None, outside_id=None, request_id=None, job_id=None,
                  actor="action-worker"):
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        identifiers = {**({"id": outside_id} if outside_id else {}), **({"job_id": job_id} if job_id else {})}
        row = await transition(tenant_id, action_id, expected, outcome, actor, result=result,
                               outside_ids=identifiers, request_id=request_id,
                               connection=conn)
        if outcome == "needs_check":
            await _enqueue_recheck(cur, tenant_id, action_id, 1)
        await enqueue_resume(cur, tenant_id, action_id, outcome)
        return row


async def dispatch_action(tenant_id, action_id: UUID, *, authorized_retry: bool = False):
    """Claim once, then make at most one write attempt, never automatically re-POST."""
    row = await _action(tenant_id, action_id)
    if not row or row["status"] != ("executing" if authorized_retry else "approved"):
        return
    if authorized_retry:
        if row["provider_attempt_started_at"] is not None:
            return
        claimed = row
    else:
        try:
            claimed = await claim_action(tenant_id, action_id, "action-worker")
        except Exception:
            current = await _action(tenant_id, action_id)
            if current and current["status"] == "approved":
                await _finish(tenant_id, action_id, "approved", "failed", result={"reason": "claim_preflight_failed"})
            return
    if claimed["status"] != "executing":
        async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
            await enqueue_resume(cur, tenant_id, action_id, claimed["status"])
        return
    try:
        connector = await _connector(tenant_id, claimed["connector"])
        credential = await get_write_credential(tenant_id, connector["id"], claimed["action_type"])
        response = await REGISTRY[claimed["action_type"]].executor(
            claimed["params_json"], credential=credential, config=connector["config"],
            proposal_id=action_id, idempotency_key=claimed["idempotency_key"])
    except Exception:
        current = await _action(tenant_id, action_id)
        if current and current["status"] == "executing":
            if current["provider_attempt_started_at"] is None:
                if authorized_retry:
                    await _finish(tenant_id, action_id, "executing", "needs_check",
                                  result={"reason": "retry_preflight_failed"})
                    return
                control = await db_pool.fetch_one("SELECT actions_enabled FROM tenants WHERE id = %s", (tenant_id,))
                blocked = (not control or not control["actions_enabled"]
                           or os.getenv("TRIAX_ACTIONS_ENABLED", "false").lower() != "true")
                await _finish(tenant_id, action_id, "executing", "blocked_by_kill_switch" if blocked else "failed",
                              result={"reason": "dispatch_preflight_failed", "definite_failure": True})
            else:
                await _finish(tenant_id, action_id, "executing", "needs_check",
                              result={"reason": "provider_outcome_uncertain"})
        return
    if response.get("outcome") == "failed":
        await _finish(tenant_id, action_id, "executing", "failed",
                      result={"reason": response.get("reason"), "definite_failure": True},
                      request_id=response.get("request_id"))
        return
    outside_id = response.get("outside_id")
    if response.get("reason") == "verification_required" and outside_id:
        try:
            verification = await REGISTRY[claimed["action_type"]].verifier(
                claimed["params_json"], credential=credential, config=connector["config"],
                proposal_id=action_id, outside_id=outside_id)
            if verification.get("outcome") == "succeeded":
                await _finish(tenant_id, action_id, "executing", "succeeded", result={"verified": True},
                              outside_id=outside_id, request_id=response.get("request_id"))
                return
        except Exception:
            pass
    await _finish(tenant_id, action_id, "executing", "needs_check",
                  result={"reason": response.get("reason") or "verification_required"},
                  outside_id=outside_id, request_id=response.get("request_id"), job_id=response.get("job_id"))


async def inspect_action(tenant_id, action_id):
    """Return a provider-backed read result without changing the action."""
    row = await _action(tenant_id, action_id)
    if not row or row["status"] != "needs_check":
        raise ValueError("Action does not require checking")
    event = await db_pool.fetch_one("""SELECT outside_object_ids FROM action_events WHERE tenant_id = %s
        AND action_id = %s AND outside_object_ids ? 'id' ORDER BY id DESC LIMIT 1""", (tenant_id, action_id))
    outside_id = (event["outside_object_ids"] or {}).get("id") if event else None
    connector = await _connector(tenant_id, row["connector"])
    if row["connector"] == "stripe":
        credential = await restricted_stripe_key(tenant_id, connector["id"])
    else:
        credential = await access_token(tenant_id, connector["id"], "shopify")
        if not outside_id:
            from actions.ownership import ticket_context, verify_action_ownership
            state = await ticket_context(tenant_id, row["ticket_id"])
            ownership = await verify_action_ownership(state, row["action_type"], row["params_json"])
            outside_id = ownership.get("order_gid")
    return await REGISTRY[row["action_type"]].verifier(
        row["params_json"], credential=credential, config=connector["config"],
        proposal_id=action_id, outside_id=outside_id)


async def recheck_action(tenant_id, action_id: UUID, *, attempt: int = 1, actor: str = "action-worker", cycle=None):
    """Re-read only. A missing or ambiguous result never triggers a write."""
    row = await _action(tenant_id, action_id)
    if not row or row["status"] != "needs_check":
        return
    try:
        verified = await inspect_action(tenant_id, action_id)
        if verified.get("outcome") == "succeeded":
            await _finish(tenant_id, action_id, "needs_check", "succeeded", result={"verified": True},
                          outside_id=verified.get("outside_id"), actor=actor)
            return
    except Exception:
        pass
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute("""INSERT INTO action_events (tenant_id, action_id, ticket_id, run_id, step_id, actor,
            event, params_hash, params_snapshot, result_summary)
            SELECT tenant_id, id, ticket_id, run_id, step_id, %s, 'rechecked', params_hash, params_json, %s
            FROM action_proposals WHERE tenant_id = %s AND id = %s AND status = 'needs_check'""",
            (actor, Jsonb({"outcome": "unconfirmed", "attempt": attempt}), tenant_id, action_id))
        await _enqueue_recheck(cur, tenant_id, action_id, attempt + 1, cycle=cycle)


async def recover_stale_actions(limit: int = 100):
    """Expire waits and conservatively recheck abandoned claims without reposting."""
    globally_disabled = os.getenv("TRIAX_ACTIONS_ENABLED", "false").lower() != "true"
    rows = await db_pool.fetch_all("""SELECT a.tenant_id, a.id, a.status, t.actions_enabled FROM action_proposals a
        JOIN tenants t ON t.id = a.tenant_id
        LEFT JOIN action_approvals ap ON ap.tenant_id = a.tenant_id AND ap.proposal_id = a.id
        WHERE (a.status IN ('proposed','approved') AND a.expires_at <= now())
           OR (a.status = 'approved' AND (%s OR NOT t.actions_enabled))
           OR (a.status = 'executing' AND COALESCE(a.claimed_at, ap.used_at) < now() - interval '2 minutes')
        ORDER BY a.created_at LIMIT %s""", (globally_disabled, limit))
    for row in rows:
        try:
            if row["status"] == "executing":
                await _finish(row["tenant_id"], row["id"], "executing", "needs_check",
                              result={"reason": "abandoned_claim"})
            elif row["status"] == "approved" and (globally_disabled or not row["actions_enabled"]):
                await _finish(row["tenant_id"], row["id"], "approved", "blocked_by_kill_switch",
                              result={"reason": "kill_switch"})
            else:
                await _finish(row["tenant_id"], row["id"], row["status"], "expired",
                              result={"reason": "approval_expired"})
        except ValueError:
            continue
    waiting = await db_pool.fetch_all("""SELECT a.tenant_id, a.id, a.status FROM action_proposals a
        JOIN procedure_runs r ON r.tenant_id = a.tenant_id AND r.id = a.run_id AND r.current_step_id = a.step_id
        WHERE r.status = 'waiting_approval' AND a.status IN
          ('succeeded','failed','needs_check','rejected','expired','blocked_by_kill_switch')
        ORDER BY a.created_at LIMIT %s""", (limit,))
    if waiting:
        async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
            for row in waiting:
                await enqueue_resume(cur, row["tenant_id"], row["id"], row["status"])
    await db_pool.execute("""UPDATE jobs SET status = 'pending', run_after = now(), updated_at = now()
        WHERE job_type IN ('action_dispatch', 'action_retry_dispatch', 'action_resume', 'action_recheck') AND status = 'processing'
          AND updated_at < now() - interval '2 minutes'""")
