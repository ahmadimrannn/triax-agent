"""Final provider read and a single durable dispatch fence."""

import hmac
import os
from datetime import datetime, timezone

from actions.credentials import get_write_credential
from actions.hashing import proposal_hash
from actions.ownership import ticket_context, verify_action_ownership
from actions.registry import REGISTRY
from tools import db_pool


async def authorize_provider_call(action_type, params, *, credential, config, proposal_id, idempotency_key):
    proposal = await db_pool.fetch_one("""SELECT * FROM action_proposals WHERE id = %s AND status = 'executing'""",
                                       (proposal_id,))
    if not proposal or proposal["action_type"] != action_type or proposal["params_json"] != params:
        raise ValueError("An executing action claim is required")
    tenant_id = proposal["tenant_id"]
    actual_hash = proposal_hash(tenant_id, proposal["ticket_id"], proposal["connector"], action_type, params)
    if not hmac.compare_digest(actual_hash, proposal["params_hash"]) or proposal["idempotency_key"] != idempotency_key:
        raise ValueError("Action claim does not match the proposal")
    state = await ticket_context(tenant_id, proposal["ticket_id"])
    verified = await verify_action_ownership(state, action_type, params)
    verified_at = datetime.now(timezone.utc)
    if verified["customer_id"] != proposal["customer_key"]:
        raise ValueError("Customer ownership changed")
    connectors = await db_pool.fetch_all("""SELECT id, config, write_secret, invoice_write_secret FROM connector_configs WHERE tenant_id = %s
        AND kind = %s AND enabled""", (tenant_id, proposal["connector"]))
    if len(connectors) != 1:
        raise ValueError("Connector is unavailable or ambiguous")
    connector = connectors[0]
    current_credential = await get_write_credential(tenant_id, connector["id"], action_type)
    supplied = credential.encode() if isinstance(credential, str) else credential
    if not isinstance(supplied, bytes) or not hmac.compare_digest(current_credential, supplied):
        raise ValueError("Action write credential changed")
    if proposal["connector"] == "shopify" and config.get("shop") != connector["config"].get("shop"):
        raise ValueError("Action connector changed")
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute("""SELECT a.*, t.actions_enabled, t.customer_id, t.identity_level,
            t.active_turn_id, v.revision, p.enabled AS policy_enabled, p.reviewer_cap_cents,
            p.max_per_customer_per_day, ap.used_at, ap.hash_seen, ap.approver_role AS approved_role, u.role AS approver_role,
            r.status AS run_status, r.thread_id AS run_thread_id, t.thread_id AS ticket_thread_id, pv.status AS version_status
            FROM action_proposals a JOIN tickets t ON t.tenant_id = a.tenant_id AND t.id = a.ticket_id
            LEFT JOIN conversation_turns v ON v.id = t.active_turn_id AND v.ticket_id = t.id
            JOIN procedure_runs r ON r.tenant_id = a.tenant_id AND r.id = a.run_id
            JOIN procedure_versions pv ON pv.tenant_id = r.tenant_id AND pv.id = r.procedure_version_id
            JOIN action_policies p ON p.tenant_id = a.tenant_id AND p.action_type = a.action_type
            JOIN action_approvals ap ON ap.tenant_id = a.tenant_id AND ap.proposal_id = a.id
            JOIN tenant_admins u ON u.tenant_id = ap.tenant_id AND u.id = ap.approver_user_id
            WHERE a.tenant_id = %s AND a.id = %s FOR UPDATE OF a, t, p, ap, u, r, pv""", (tenant_id, proposal_id))
        row = await cur.fetchone()
        if (not row or row["status"] != "executing" or row["used_at"] is None or not row["actions_enabled"]
                or row["run_status"] != "waiting_approval" or row["version_status"] == "stopped"
                or row["run_thread_id"] != row["ticket_thread_id"]
                or not row["policy_enabled"] or os.getenv("TRIAX_ACTIONS_ENABLED", "false").lower() != "true"
                or row["provider_attempt_started_at"] is not None or row["expires_at"] <= datetime.now(timezone.utc)
                or row["params_hash"] != actual_hash or str(row["customer_id"] or "") != verified["customer_id"]
                or not hmac.compare_digest(row["hash_seen"], actual_hash)
                or row["identity_level"] != "verified" or str(row["active_turn_id"] or "") != verified["turn_id"]
                or row["revision"] != verified["turn_revision"] or row["counter_day"] is None
                or row["counter_day"] != datetime.now(timezone.utc).date()
                or row["max_per_customer_per_day"] <= 0 or row["approver_role"] != row["approved_role"]
                or (datetime.now(timezone.utc) - verified_at).total_seconds() > 30):
            raise ValueError("Action is no longer eligible for execution")
        try:
            ceiling = int(os.getenv("TRIAX_ACTION_HARD_CEILING_CENTS", "0"))
            typed = REGISTRY[action_type].inputs.model_validate(params)
            required = REGISTRY[action_type].required_role(typed, row["reviewer_cap_cents"], ceiling)
        except (KeyError, ValueError) as exc:
            raise ValueError("Action policy is invalid") from exc
        if required == "admin" and row["approver_role"] not in {"admin", "owner"}:
            raise ValueError("Administrator approval is required")
        await cur.execute("""SELECT count FROM action_customer_daily_counters WHERE tenant_id = %s
            AND action_type = %s AND customer_key = %s AND day_utc = %s FOR UPDATE""",
            (tenant_id, action_type, row["customer_key"], row["counter_day"]))
        counter = await cur.fetchone()
        if not counter or not 0 < counter["count"] <= row["max_per_customer_per_day"]:
            raise ValueError("Customer action limit changed")
        invoice = action_type == "resend_invoice"
        await cur.execute("""SELECT config, CASE WHEN %s THEN invoice_write_secret ELSE write_secret END AS secret
            FROM connector_configs WHERE tenant_id = %s AND id = %s AND enabled
            AND (CASE WHEN %s THEN invoice_write_enabled ELSE write_enabled END)
            AND (CASE WHEN %s THEN invoice_write_secret ELSE write_secret END) IS NOT NULL FOR UPDATE""",
            (invoice, tenant_id, connector["id"], invoice, invoice))
        locked_connector = await cur.fetchone()
        prior_secret = connector["invoice_write_secret"] if invoice else connector["write_secret"]
        if (not locked_connector or prior_secret is None
                or not hmac.compare_digest(bytes(locked_connector["secret"]), bytes(prior_secret))
                or locked_connector["config"] != connector["config"]):
            raise ValueError("Action connector is disabled")
        await cur.execute("""UPDATE action_proposals SET provider_attempt_started_at = now()
            WHERE tenant_id = %s AND id = %s AND status = 'executing' AND provider_attempt_started_at IS NULL
            RETURNING id""", (tenant_id, proposal_id))
        if not await cur.fetchone():
            raise ValueError("Action dispatch was already claimed")
    return {"order_gid": verified.get("order_gid")}
