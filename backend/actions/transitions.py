"""One atomic action transition and corresponding append-only audit event."""

import hmac
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from psycopg.types.json import Jsonb
from actions.hashing import proposal_hash
from actions.registry import REGISTRY
from tools import db_pool

ALLOWED = {
    "proposed": {"approved", "rejected", "expired", "blocked_by_kill_switch"},
    "approved": {"executing", "expired", "blocked_by_kill_switch"},
    "executing": {"succeeded", "failed", "needs_check"},
    "needs_check": {"succeeded", "failed"},
    "succeeded": set(), "failed": set(), "rejected": set(), "expired": set(),
    "blocked_by_kill_switch": set(),
}


@asynccontextmanager
async def _connection(existing):
    if existing is not None:
        yield existing
    else:
        async with db_pool.get_db_connection() as conn:
            yield conn


async def transition(tenant_id, action_id, expected: str, target: str, actor: str, *, result: dict | None = None,
                     outside_ids: dict | None = None, request_id: str | None = None, connection=None) -> dict:
    if target not in ALLOWED.get(expected, set()) or not actor:
        raise ValueError("Illegal action transition")
    preflight = None
    if target == "executing":
        if connection is not None:
            raise ValueError("Claim requires fresh provider verification outside a transaction")
        from actions.ownership import ticket_context, verify_action_ownership
        candidate = await db_pool.fetch_one("""SELECT a.ticket_id, a.action_type, a.params_json, a.params_hash, a.customer_key,
            t.actions_enabled, COALESCE(p.enabled, FALSE) AS policy_enabled
            FROM action_proposals a JOIN tenants t ON t.id = a.tenant_id
            LEFT JOIN action_policies p ON p.tenant_id = a.tenant_id AND p.action_type = a.action_type
            WHERE a.tenant_id = %s AND a.id = %s AND a.status = 'approved'""", (tenant_id, action_id))
        if not candidate:
            raise ValueError("Action state changed or action not found")
        definition = REGISTRY.get(candidate["action_type"])
        if not definition:
            raise ValueError("Unknown action type")
        invoice = candidate["action_type"] == "resend_invoice"
        scopes = await db_pool.fetch_all("""SELECT id FROM connector_configs WHERE tenant_id = %s AND kind = %s
            AND enabled AND (CASE WHEN %s THEN invoice_write_enabled ELSE write_enabled END)
            AND (CASE WHEN %s THEN invoice_write_secret ELSE write_secret END) IS NOT NULL""",
            (tenant_id, definition.connector, invoice, invoice))
        if (os.getenv("TRIAX_ACTIONS_ENABLED", "false").lower() == "true"
                and candidate["actions_enabled"] and candidate["policy_enabled"] and len(scopes) == 1):
            context = await ticket_context(tenant_id, candidate["ticket_id"])
            preflight = await verify_action_ownership(context, candidate["action_type"], candidate["params_json"])
            if candidate["customer_key"] != preflight["customer_id"]:
                raise ValueError("Action customer does not match the verified ticket")
            preflight["params_hash"] = candidate["params_hash"]
            preflight["checked_at"] = datetime.now(timezone.utc)
    async with _connection(connection) as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("SELECT * FROM action_proposals WHERE tenant_id = %s AND id = %s FOR UPDATE",
                                  (tenant_id, action_id))
                row = await cur.fetchone()
                if not row or row["status"] != expected:
                    raise ValueError("Action state changed or action not found")
                if preflight is not None:
                    await cur.execute("""SELECT t.customer_id, t.identity_level, t.active_turn_id, v.revision
                        FROM tickets t LEFT JOIN conversation_turns v ON v.id = t.active_turn_id AND v.ticket_id = t.id
                        WHERE t.tenant_id = %s AND t.id = %s FOR UPDATE OF t""", (tenant_id, row["ticket_id"]))
                    ticket = await cur.fetchone()
                    if (not ticket or ticket["identity_level"] != "verified"
                            or str(ticket["customer_id"] or "") != preflight["customer_id"]
                            or str(ticket["active_turn_id"] or "") != preflight["turn_id"]
                            or ticket["revision"] != preflight["turn_revision"]
                            or row["params_hash"] != preflight["params_hash"]
                            or (datetime.now(timezone.utc) - preflight["checked_at"]).total_seconds() > 30):
                        raise ValueError("Action verification is stale")
                if target in {"approved", "executing"}:
                    actual_hash = proposal_hash(tenant_id, row["ticket_id"], row["connector"],
                                                row["action_type"], row["params_json"])
                    if not hmac.compare_digest(actual_hash, row["params_hash"]):
                        raise ValueError("Action parameters do not match the stored hash")
                    await cur.execute("""SELECT a.approver_user_id, a.approver_role, a.hash_seen, a.used_at,
                               u.role AS current_role, p.reviewer_cap_cents, p.max_per_customer_per_day,
                               p.enabled AS policy_enabled, t.actions_enabled
                           FROM action_approvals a JOIN tenant_admins u
                             ON u.tenant_id = a.tenant_id AND u.id = a.approver_user_id
                           JOIN action_policies p ON p.tenant_id = a.tenant_id AND p.action_type = %s
                           JOIN tenants t ON t.id = a.tenant_id
                           WHERE a.tenant_id = %s AND a.proposal_id = %s FOR UPDATE OF a, p, t""",
                        (row["action_type"], tenant_id, action_id))
                    approval = await cur.fetchone()
                    if (not approval or approval["used_at"] is not None
                            or not hmac.compare_digest(approval["hash_seen"], actual_hash)
                            or approval["current_role"] != approval["approver_role"]
                            or (target == "approved" and str(approval["approver_user_id"]) != str(actor))
                            or row["expires_at"] <= datetime.now(timezone.utc)):
                        raise ValueError("Approval is invalid, expired, or already used")
                    invoice = row["action_type"] == "resend_invoice"
                    await cur.execute("""SELECT id FROM connector_configs WHERE tenant_id = %s AND kind = %s
                        AND enabled AND (CASE WHEN %s THEN invoice_write_enabled ELSE write_enabled END)
                        AND (CASE WHEN %s THEN invoice_write_secret ELSE write_secret END) IS NOT NULL
                        ORDER BY id FOR UPDATE""", (tenant_id, row["connector"], invoice, invoice))
                    enabled_connectors = await cur.fetchall()
                    enabled = (os.getenv("TRIAX_ACTIONS_ENABLED", "false").lower() == "true"
                               and approval["policy_enabled"] and approval["actions_enabled"]
                               and len(enabled_connectors) == 1)
                    if not enabled:
                        if target == "approved":
                            raise ValueError("Action writes are disabled")
                        target = "blocked_by_kill_switch"
                    else:
                        if target == "executing" and preflight is None:
                            raise ValueError("Action verification is required before claiming")
                        try:
                            ceiling = int(os.getenv("TRIAX_ACTION_HARD_CEILING_CENTS", "0"))
                            params = REGISTRY[row["action_type"]].inputs.model_validate(row["params_json"])
                            required = REGISTRY[row["action_type"]].required_role(params, approval["reviewer_cap_cents"], ceiling)
                        except (KeyError, ValueError) as exc:
                            raise ValueError("Action policy is invalid") from exc
                        if required == "admin" and approval["current_role"] not in {"admin", "owner"}:
                            raise ValueError("Administrator approval is required")
                        if target == "executing":
                            limit = approval["max_per_customer_per_day"]
                            await cur.execute("""INSERT INTO action_customer_daily_counters
                                (tenant_id, action_type, customer_key, day_utc, count)
                                SELECT %s, %s, %s, (now() AT TIME ZONE 'UTC')::date, 1 WHERE %s > 0
                                ON CONFLICT (tenant_id, action_type, customer_key, day_utc) DO UPDATE
                                SET count = action_customer_daily_counters.count + 1
                                WHERE action_customer_daily_counters.count < %s RETURNING day_utc""",
                                (tenant_id, row["action_type"], row["customer_key"], limit, limit))
                            reservation = await cur.fetchone()
                            if not reservation:
                                raise ValueError("Customer action limit reached")
                await cur.execute("""UPDATE action_proposals SET status = %s
                    WHERE tenant_id = %s AND id = %s AND status = %s AND params_hash = %s
                      AND (%s <> 'executing' OR (expires_at > clock_timestamp() AND EXISTS (
                        SELECT 1 FROM action_approvals a WHERE a.tenant_id = action_proposals.tenant_id
                        AND a.proposal_id = action_proposals.id AND a.used_at IS NULL
                        AND a.hash_seen = action_proposals.params_hash))) RETURNING *""",
                    (target, tenant_id, action_id, expected, row["params_hash"], target))
                row = await cur.fetchone()
                if not row:
                    raise ValueError("Action state changed or action not found")
                if target == "executing":
                    await cur.execute("UPDATE action_proposals SET counter_day = %s WHERE tenant_id = %s AND id = %s",
                                      (reservation["day_utc"], tenant_id, action_id))
                    await cur.execute("""UPDATE action_approvals SET used_at = now()
                        WHERE tenant_id = %s AND proposal_id = %s AND used_at IS NULL RETURNING proposal_id""",
                        (tenant_id, action_id))
                    if not await cur.fetchone():
                        raise ValueError("Approval was already used")
                if (expected == "executing" and target == "failed" and (result or {}).get("definite_failure") is True
                        and row.get("counter_day") is not None):
                    await cur.execute("""UPDATE action_customer_daily_counters SET count = count - 1
                        WHERE tenant_id = %s AND action_type = %s AND customer_key = %s AND day_utc = %s
                          AND count > 0 RETURNING count""",
                        (tenant_id, row["action_type"], row["customer_key"], row["counter_day"]))
                    if not await cur.fetchone():
                        raise ValueError("Daily counter reservation is unavailable")
                await cur.execute("""INSERT INTO action_events
                    (tenant_id, action_id, ticket_id, run_id, step_id, actor, event, params_hash,
                     params_snapshot, result_summary, outside_object_ids, request_id)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (tenant_id, action_id, row["ticket_id"], row["run_id"], row["step_id"], actor,
                     target, row["params_hash"], Jsonb(row["params_json"]), Jsonb(result or {}),
                     Jsonb(outside_ids or {}), request_id))
                return row
