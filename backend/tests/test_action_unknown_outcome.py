"""Unknown provider outcomes require a read before success."""
from unittest.mock import AsyncMock
from uuid import uuid4
import pytest
from actions import providers, precall, execution
from actions.approval import approve_action
from test_action_audit import action_db
from test_action_hash_approval import configure_approval, configure_ownership
from types import SimpleNamespace
from actions.hashing import idempotency_key

@pytest.mark.asyncio
async def test_timeout_then_read_finds_refund_without_second_post(monkeypatch):
    proposal_id = uuid4()
    params = {"order_id":"1001", "payment_id":"pi_123", "amount_cents":4200, "currency":"USD"}
    calls = []
    refund = {"id":"re_123", "status":"succeeded", "amount":4200, "currency":"usd", "payment_intent":"pi_123",
              "metadata":{"triax_proposal_id":str(proposal_id)}}
    async def fake_request(method, url, **kwargs):
        calls.append((method, url))
        if method == "POST":
            return {"outcome":"needs_check", "reason":"provider_outcome_uncertain"}
        if url.endswith("/refunds"):
            return {"outcome":"received", "body":{"data":[refund], "has_more":False}}
        return {"outcome":"received", "body":refund}
    monkeypatch.setattr(precall, "authorize_provider_call", AsyncMock())
    monkeypatch.setattr(providers, "_request", fake_request)
    first = await providers._execute_action("refund_order", params, credential="rk_test_fake", config={},
        proposal_id=proposal_id, idempotency_key=idempotency_key(proposal_id))
    assert first["outcome"] == "needs_check"
    verification = await providers.verify_action("refund_order", params, credential="rk_test_fake", config={},
        proposal_id=proposal_id, outside_id=None)
    assert verification["outcome"] == "succeeded"
    assert [method for method, _ in calls].count("POST") == 1

@pytest.mark.asyncio
async def test_dispatch_timeout_persists_needs_check_then_rechecks_without_repost(action_db, monkeypatch):
    admin, tenant, ticket, _, action, _, _ = action_db
    reviewer = await configure_approval(admin,tenant,monkeypatch)
    await configure_ownership(admin,tenant,ticket,monkeypatch)
    await approve_action(tenant,action,reviewer)
    writes = []
    async def fake_executor(params, **kwargs):
        writes.append(kwargs["idempotency_key"])
        await admin.execute("UPDATE action_proposals SET provider_attempt_started_at = now() WHERE tenant_id = %s AND id = %s", (tenant,action))
        raise TimeoutError("response lost after fake provider succeeded")
    monkeypatch.setattr(execution, "_connector", AsyncMock(return_value={"id":uuid4(), "config":{}}))
    monkeypatch.setattr(execution, "get_write_credential", AsyncMock(return_value=b"rk_test_fake"))
    monkeypatch.setattr(execution, "REGISTRY", {"refund_order":SimpleNamespace(executor=fake_executor)})
    await execution.dispatch_action(tenant,action)
    async with admin.cursor() as cur:
        await cur.execute("SELECT status FROM action_proposals WHERE tenant_id = %s AND id = %s", (tenant,action))
        assert (await cur.fetchone())["status"] == "needs_check"
    monkeypatch.setattr(execution, "inspect_action", AsyncMock(return_value={"outcome":"succeeded", "outside_id":"re_123"}))
    await execution.recheck_action(tenant,action)
    await execution.dispatch_action(tenant,action)
    async with admin.cursor() as cur:
        await cur.execute("SELECT status FROM action_proposals WHERE tenant_id = %s AND id = %s", (tenant,action))
        assert (await cur.fetchone())["status"] == "succeeded"
    assert writes == [idempotency_key(action)]
