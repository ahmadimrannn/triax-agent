"""Typed refund authorization boundaries."""
import pytest
import asyncio
from uuid import uuid4
from psycopg.types.json import Jsonb
from actions.approval import claim_action
from actions.hashing import idempotency_key, proposal_hash
from actions.approval import approve_action, ActionApprovalError
from test_action_audit import action_db
from test_action_hash_approval import configure_approval, configure_ownership
from actions.registry import REGISTRY
from unittest.mock import AsyncMock
from actions import ownership
from actions import proposals

@pytest.mark.parametrize("amount,expected", [(1000, "reviewer"), (1001, "admin")])
def test_reviewer_cap_requires_admin_above_limit(amount, expected):
    action = REGISTRY["refund_order"]
    params = action.inputs.model_validate({"order_id":"1001", "payment_id":"pi_123", "amount_cents":amount, "currency":"USD"})
    assert action.required_role(params, reviewer_cap_cents=1000, hard_ceiling_cents=5000) == expected

def test_global_hard_ceiling_cannot_be_exceeded():
    action = REGISTRY["refund_order"]
    params = action.inputs.model_validate({"order_id":"1001", "payment_id":"pi_123", "amount_cents":5001, "currency":"USD"})
    with pytest.raises(ValueError, match="hard ceiling"):
        action.required_role(params, reviewer_cap_cents=1000, hard_ceiling_cents=5000)

@pytest.mark.asyncio
async def test_above_cap_requires_admin(action_db, monkeypatch):
    admin, tenant, _, _, action, _, _ = action_db
    reviewer = await configure_approval(admin, tenant, monkeypatch)
    await admin.execute("UPDATE action_policies SET reviewer_cap_cents = 1000 WHERE tenant_id = %s", (tenant,))
    with pytest.raises(ActionApprovalError, match="Administrator approval is required"):
        await approve_action(tenant,action,reviewer)
    administrator = uuid4()
    await admin.execute("INSERT INTO tenant_admins (id,tenant_id,role) VALUES (%s,%s,'admin')", (administrator,tenant))
    result = await approve_action(tenant,action,administrator)
    assert result["status"] == "approved"

@pytest.mark.asyncio
async def test_daily_customer_cap_is_atomic_across_two_claims(action_db, monkeypatch):
    admin, tenant, ticket, run, action, params, _ = action_db
    reviewer = await configure_approval(admin, tenant, monkeypatch)
    await configure_ownership(admin, tenant, ticket, monkeypatch)
    second_run, second_action = uuid4(), uuid4()
    await admin.execute("""INSERT INTO procedure_runs (id,tenant_id,ticket_id,issue_id,procedure_version_id,status,current_step_id,thread_id,origin_thread_id)
        SELECT %s,tenant_id,ticket_id,'1',procedure_version_id,'waiting_approval','refund','test','test' FROM procedure_runs WHERE tenant_id = %s AND id = %s""", (second_run,tenant,run))
    digest = proposal_hash(tenant,ticket,"stripe","refund_order",params)
    await admin.execute("""INSERT INTO action_proposals (id,tenant_id,ticket_id,run_id,step_id,connector,action_type,
        params_json,params_hash,plain_text,amount_cents,currency,customer_key,idempotency_key)
        VALUES (%s,%s,%s,%s,'refund','stripe','refund_order',%s,%s,'Refund',4200,'USD','customer',%s)""",
        (second_action,tenant,ticket,second_run,Jsonb(params),digest,idempotency_key(second_action)))
    await approve_action(tenant,action,reviewer)
    await approve_action(tenant,second_action,reviewer)
    outcomes = await asyncio.gather(claim_action(tenant,action,"worker-1"), claim_action(tenant,second_action,"worker-2"),
                                    return_exceptions=True)
    assert sum(isinstance(value, dict) and value["status"] == "executing" for value in outcomes) == 1
    assert sum(isinstance(value, ActionApprovalError) for value in outcomes) == 1
    async with admin.cursor() as cur:
        await cur.execute("SELECT count FROM action_customer_daily_counters WHERE tenant_id = %s", (tenant,))
        assert (await cur.fetchone())["count"] == 1

@pytest.mark.asyncio
async def test_refund_above_paid_minus_refunded_is_rejected(monkeypatch):
    state = {"tenant_id":uuid4(), "customer_id":"customer", "turn_id":"turn", "turn_revision":1}
    params = {"order_id":"1001", "payment_id":"pi_123", "amount_cents":4200, "currency":"USD"}
    monkeypatch.setattr(ownership, "verified_identity", AsyncMock(return_value={"email":"buyer@example.test"}))
    monkeypatch.setattr(ownership, "read_operation", AsyncMock(return_value={"order_id":"1001", "order_gid":"gid://shopify/Order/1", "payment_id":"pi_123"}))
    monkeypatch.setattr(ownership.db_pool, "fetch_all", AsyncMock(return_value=[{"id":uuid4(), "health":"healthy", "health_generation":1}]))
    monkeypatch.setattr(ownership, "restricted_stripe_key", AsyncMock(return_value="rk_test_fake"))
    class FakeStripe:
        def __init__(self, key):
            pass
        async def list_for_customer(self, resource, **kwargs):
            if resource == "customers":
                return {"data":[{"id":"cus_1", "email":"buyer@example.test"}], "has_more":False}
            return {"data":[{"id":"ch_1", "payment_intent":"pi_123", "customer":"cus_1", "status":"succeeded", "paid":True,
                "captured":True, "disputed":False, "billing_details":{"email":"buyer@example.test"}, "currency":"usd",
                "amount_captured":5000, "amount_refunded":1000}], "has_more":False}
    async def fake_audit(runner, state, connector, email, request, secrets, **kwargs):
        return await request()
    monkeypatch.setattr(ownership, "StripeReadClient", FakeStripe)
    monkeypatch.setattr(ownership, "audited_read", fake_audit)
    with pytest.raises(ValueError, match="refundable balance"):
        await ownership.verify_action_ownership(state,"refund_order",params)


@pytest.mark.asyncio
@pytest.mark.parametrize("description,duplicate,success", [
    ("Shopify payment AbCd0123456789abcdefghij", False, True),
    ("Shopify payment XAbCd0123456789abcdefghijY", False, False),
    ("Shopify payment AbCd0123456789abcdefghij", True, False),
])
async def test_shopify_payment_mapping_requires_unique_stripe_match(monkeypatch, description, duplicate, success):
    state = {"tenant_id": uuid4(), "customer_id": "customer", "turn_id": "turn", "turn_revision": 1}
    params = {"order_id": "1001", "payment_id": "AbCd0123456789abcdefghij", "amount_cents": 1000, "currency": "USD"}
    monkeypatch.setattr(ownership, "verified_identity", AsyncMock(return_value={"email": "buyer@example.test"}))
    monkeypatch.setattr(ownership, "read_operation", AsyncMock(return_value={
        "order_id": "1001", "order_gid": "gid://shopify/Order/1", "payment_id": params["payment_id"]}))
    monkeypatch.setattr(ownership.db_pool, "fetch_all", AsyncMock(return_value=[{"id": uuid4(), "health": "healthy", "health_generation": 1}]))
    monkeypatch.setattr(ownership, "restricted_stripe_key", AsyncMock(return_value="rk_test_fake"))

    class FakeStripe:
        def __init__(self, key):
            pass

        async def list_for_customer(self, resource, **kwargs):
            if resource == "customers":
                return {"data": [{"id": "cus_1", "email": "buyer@example.test"}], "has_more": False}
            charge = {"id": "ch_1", "payment_intent": "pi_123", "customer": "cus_1", "status": "succeeded",
                      "paid": True, "captured": True, "disputed": False,
                      "billing_details": {"email": "buyer@example.test"}, "currency": "usd",
                      "amount_captured": 5000, "amount_refunded": 0}
            return {"data": [charge, charge] if duplicate else [charge], "has_more": False}

        async def get(self, resource, identifier):
            return {"id": identifier, "description": description}

    async def fake_audit(runner, state, connector, email, request, secrets, **kwargs):
        return await request()

    monkeypatch.setattr(ownership, "StripeReadClient", FakeStripe)
    monkeypatch.setattr(ownership, "audited_read", fake_audit)
    if success:
        result = await ownership.verify_action_ownership(state, "refund_order", params)
        assert result["payment_id"] == "pi_123"
        result = await ownership.verify_action_ownership(state, "refund_order", {**params, "payment_id": "pi_123"})
        assert result["payment_id"] == "pi_123"
    else:
        with pytest.raises(ValueError, match="unavailable or ambiguous"):
            await ownership.verify_action_ownership(state, "refund_order", params)


@pytest.mark.asyncio
async def test_proposal_persists_resolved_payment_id(monkeypatch):
    state = {"tenant_id": uuid4()}
    params = {"order_id": "1001", "payment_id": "AbCd0123456789abcdefghij", "amount_cents": 1000, "currency": "USD"}
    monkeypatch.setenv("TRIAX_ACTIONS_ENABLED", "true")
    monkeypatch.setattr(proposals.db_pool, "fetch_one", AsyncMock(return_value={"enabled": True}))
    monkeypatch.setattr(proposals, "verify_action_ownership", AsyncMock(return_value={"payment_id": "pi_123"}))
    prepared = await proposals.prepare_action(state, "refund_order", params)
    assert prepared["params"]["payment_id"] == "pi_123"
    assert params["payment_id"] == "AbCd0123456789abcdefghij"
