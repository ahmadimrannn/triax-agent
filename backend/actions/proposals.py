"""Prepare and atomically persist an allowlisted procedure action proposal."""

import os
from datetime import datetime, timezone
from uuid import uuid4

from psycopg.types.json import Jsonb
from actions.hashing import idempotency_key, proposal_hash
from actions.ownership import verify_action_ownership
from actions.registry import REGISTRY
from tools import db_pool


async def prepare_action(state, action_type, params):
    definition = REGISTRY.get(action_type)
    if not definition:
        raise ValueError("Unknown action type")
    enabled = await db_pool.fetch_one("""SELECT 1 FROM tenants t JOIN action_policies p ON p.tenant_id = t.id
        WHERE t.id = %s AND t.actions_enabled AND p.action_type = %s AND p.enabled""", (state["tenant_id"], action_type))
    if not enabled or os.getenv("TRIAX_ACTIONS_ENABLED", "false").lower() != "true":
        raise ValueError("Action writes are disabled")
    typed = definition.inputs.model_validate(params)
    clean = typed.model_dump(mode="json")
    ownership = await verify_action_ownership(state, action_type, clean)
    if action_type == "refund_order":
        clean["payment_id"] = ownership["payment_id"]
    ownership["checked_at"] = datetime.now(timezone.utc)
    return {"definition": definition, "params": clean, "ownership": ownership}


async def insert_proposal(cur, state, run_id, step_id, prepared):
    """Insert under the caller's run and ticket locks in the same transaction."""
    tenant_id, ticket_id = state["tenant_id"], state["ticket_id"]
    definition, params, ownership = prepared["definition"], prepared["params"], prepared["ownership"]
    if (ownership["customer_id"] != str(state.get("customer_id") or "")
            or ownership["turn_id"] != str(state.get("turn_id") or "")
            or ownership["turn_revision"] != state.get("turn_revision")
            or (datetime.now(timezone.utc) - ownership["checked_at"]).total_seconds() > 30):
        raise ValueError("Customer identity changed during action preparation")
    await cur.execute("""SELECT p.enabled, p.reviewer_cap_cents, p.max_per_customer_per_day, t.actions_enabled
        FROM action_policies p JOIN tenants t ON t.id = p.tenant_id
        WHERE p.tenant_id = %s AND p.action_type = %s FOR UPDATE OF p, t""",
        (tenant_id, definition.action_type))
    policy = await cur.fetchone()
    if (not policy or not policy["enabled"] or not policy["actions_enabled"]
            or os.getenv("TRIAX_ACTIONS_ENABLED", "false").lower() != "true"):
        raise ValueError("Action writes are disabled")
    invoice = definition.action_type == "resend_invoice"
    await cur.execute("""SELECT id FROM connector_configs WHERE tenant_id = %s AND kind = %s AND enabled
        AND (CASE WHEN %s THEN invoice_write_enabled ELSE write_enabled END)
        AND (CASE WHEN %s THEN invoice_write_secret ELSE write_secret END) IS NOT NULL ORDER BY id FOR UPDATE""",
        (tenant_id, definition.connector, invoice, invoice))
    if len(await cur.fetchall()) != 1:
        raise ValueError("Action write scope is unavailable or ambiguous")
    try:
        hard_ceiling = int(os.getenv("TRIAX_ACTION_HARD_CEILING_CENTS", "0"))
        typed = definition.inputs.model_validate(params)
        definition.required_role(typed, policy["reviewer_cap_cents"], hard_ceiling)
    except (ValueError, TypeError) as exc:
        raise ValueError("Action exceeds a configured limit") from exc
    limit = policy["max_per_customer_per_day"]
    await cur.execute("""SELECT count FROM action_customer_daily_counters WHERE tenant_id = %s
        AND action_type = %s AND customer_key = %s AND day_utc = (now() AT TIME ZONE 'UTC')::date""",
        (tenant_id, definition.action_type, ownership["customer_id"]))
    counter = await cur.fetchone()
    if limit <= 0 or (counter and counter["count"] >= limit):
        raise ValueError("Customer action limit reached")
    action_id = uuid4()
    digest = proposal_hash(tenant_id, ticket_id, definition.connector, definition.action_type, params)
    await cur.execute("""INSERT INTO action_proposals
        (id, tenant_id, ticket_id, run_id, step_id, connector, action_type, params_json, params_hash,
         plain_text, amount_cents, currency, customer_key, idempotency_key)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (tenant_id, run_id, step_id) DO NOTHING RETURNING id, params_hash""",
        (action_id, tenant_id, ticket_id, run_id, step_id, definition.connector, definition.action_type,
         Jsonb(params), digest, definition.render(typed), params.get("amount_cents"), params.get("currency"),
         ownership["customer_id"], idempotency_key(action_id)))
    created = await cur.fetchone()
    if not created:
        await cur.execute("""SELECT id, params_hash FROM action_proposals
            WHERE tenant_id = %s AND run_id = %s AND step_id = %s""", (tenant_id, run_id, step_id))
        created = await cur.fetchone()
        if not created or created["params_hash"] != digest:
            raise ValueError("An incompatible proposal already exists")
    return created["id"]
