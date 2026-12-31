"""Action identity, parameter integrity, and single-use transition contracts."""
import asyncio
from uuid import uuid4
from test_action_audit import action_db
from actions.approval import approve_action, claim_action, ActionApprovalError
from unittest.mock import AsyncMock
import pytest
from actions.hashing import proposal_hash, idempotency_key
from actions.transitions import ALLOWED, transition


def test_canonical_hash_binds_tenant_ticket_type_and_exact_amount():
    tenant, ticket = uuid4(), uuid4()
    params = {"order_id":"1001", "payment_id":"pi_123", "amount_cents":4200, "currency":"USD"}
    original = proposal_hash(tenant, ticket, "stripe", "refund_order", params)
    assert original == proposal_hash(tenant, ticket, "stripe", "refund_order", dict(reversed(list(params.items()))))
    assert original != proposal_hash(tenant, ticket, "stripe", "refund_order", {**params, "amount_cents":4201})
    assert original != proposal_hash(uuid4(), ticket, "stripe", "refund_order", params)
    assert original != proposal_hash(tenant, uuid4(), "stripe", "refund_order", params)
    assert idempotency_key(tenant) == idempotency_key(tenant)

@pytest.mark.asyncio
async def test_terminal_action_cannot_transition_to_executing():
    for status in ("succeeded", "rejected", "expired", "blocked_by_kill_switch"):
        assert "executing" not in ALLOWED[status]
        with pytest.raises(ValueError, match="Illegal action transition"):
            await transition(uuid4(), uuid4(), status, "executing", "reviewer")

async def configure_approval(admin, tenant, monkeypatch):
    reviewer = uuid4()
    monkeypatch.setenv("TRIAX_ACTIONS_ENABLED", "true")
    monkeypatch.setenv("TRIAX_ACTION_HARD_CEILING_CENTS", "10000")
    await admin.execute("UPDATE tenants SET actions_enabled = true WHERE id = %s", (tenant,))
    await admin.execute("INSERT INTO tenant_admins (id,tenant_id,role) VALUES (%s,%s,'reviewer')", (reviewer,tenant))
    await admin.execute("""INSERT INTO action_policies (tenant_id,action_type,enabled,reviewer_cap_cents,max_per_customer_per_day)
        VALUES (%s,'refund_order',true,5000,1)""", (tenant,))
    await admin.execute("""INSERT INTO connector_configs (id,tenant_id,kind,enabled,write_enabled,write_secret)
        VALUES (%s,%s,'stripe',true,true,%s)""", (uuid4(),tenant,b'fixture'))
    return reviewer

@pytest.mark.asyncio
async def test_concurrent_approval_is_single_use(action_db, monkeypatch):
    admin, tenant, _, _, action, _, _ = action_db
    reviewer = await configure_approval(admin, tenant, monkeypatch)
    outcomes = await asyncio.gather(approve_action(tenant,action,reviewer), approve_action(tenant,action,reviewer),
                                    return_exceptions=True)
    assert sum(isinstance(value, dict) for value in outcomes) == 1
    assert sum(isinstance(value, ActionApprovalError) for value in outcomes) == 1
    async with admin.cursor() as cur:
        await cur.execute("SELECT count(*) AS count FROM action_approvals WHERE tenant_id = %s AND proposal_id = %s", (tenant,action))
        assert (await cur.fetchone())["count"] == 1
        await cur.execute("SELECT count(*) AS count FROM jobs WHERE tenant_id = %s AND job_type = 'action_dispatch'", (tenant,))
        assert (await cur.fetchone())["count"] == 1

@pytest.mark.asyncio
async def test_forged_parameters_are_rejected_before_approval(action_db, monkeypatch):
    admin, tenant, _, _, action, _, _ = action_db
    reviewer = await configure_approval(admin, tenant, monkeypatch)
    await admin.execute("ALTER TABLE action_proposals DISABLE TRIGGER action_proposals_immutable")
    try:
        await admin.execute("UPDATE action_proposals SET params_json = jsonb_set(params_json, '{payment_id}', '\"pi_forged\"') WHERE id = %s", (action,))
    finally:
        await admin.execute("ALTER TABLE action_proposals ENABLE TRIGGER action_proposals_immutable")
    with pytest.raises(ActionApprovalError, match="parameters no longer match"):
        await approve_action(tenant,action,reviewer)

async def configure_ownership(admin, tenant, ticket, monkeypatch):
    from actions import ownership
    turn = uuid4()
    await admin.execute("INSERT INTO conversation_turns (id,ticket_id,revision) VALUES (%s,%s,1)", (turn,ticket))
    await admin.execute("UPDATE tickets SET customer_id = 'customer', identity_level = 'verified', active_turn_id = %s, thread_id = 'test' WHERE tenant_id = %s AND id = %s", (turn,tenant,ticket))
    monkeypatch.setattr(ownership, "ticket_context", AsyncMock(return_value={"thread_id":"test"}))
    monkeypatch.setattr(ownership, "verify_action_ownership", AsyncMock(return_value={
        "customer_id":"customer", "turn_id":str(turn), "turn_revision":1}))

@pytest.mark.asyncio
async def test_concurrent_claim_is_single_use(action_db, monkeypatch):
    admin, tenant, ticket, _, action, _, _ = action_db
    reviewer = await configure_approval(admin, tenant, monkeypatch)
    await configure_ownership(admin, tenant, ticket, monkeypatch)
    await approve_action(tenant, action, reviewer)
    outcomes = await asyncio.gather(claim_action(tenant,action,"worker-1"), claim_action(tenant,action,"worker-2"),
                                    return_exceptions=True)
    assert sum(isinstance(value, dict) and value["status"] == "executing" for value in outcomes) == 1
    assert sum(isinstance(value, ActionApprovalError) for value in outcomes) == 1
    async with admin.cursor() as cur:
        await cur.execute("SELECT count FROM action_customer_daily_counters WHERE tenant_id = %s", (tenant,))
        assert (await cur.fetchone())["count"] == 1
        await cur.execute("SELECT count(*) AS count FROM action_events WHERE tenant_id = %s AND action_id = %s AND event = 'executing'", (tenant,action))
        assert (await cur.fetchone())["count"] == 1
