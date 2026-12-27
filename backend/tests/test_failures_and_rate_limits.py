import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from api.main import app
from config import llm as llm_mod
from graph.nodes.draft_agent_node import draft_agent_node
from tools import db_pool
from tools.database.jobs import claim_next_job, enqueue_job, fail_or_dead_letter_job
from tools.database.tenants import create_tenant
from tools.database.ticket_actions import mark_ticket_failed, write_ticket
from utils.resilience import ToolExecutionError, extract_retry_delay_seconds
from worker import process_one_job


class _Fake429Error(Exception):
    status_code = 429


@pytest.mark.asyncio
async def test_429_retry_delay_over_20s_stops_retrying_and_keeps_one_limiter_slot():
    calls = 0

    class FakeRunnable:
        async def ainvoke(self, *args, **kwargs):
            nonlocal calls
            calls += 1
            raise _Fake429Error("429 RESOURCE_EXHAUSTED. Please retry in 55s.")

    assert extract_retry_delay_seconds(_Fake429Error("retryDelay: '55s'")) == 55.0

    with pytest.raises(ToolExecutionError, match="retryDelay=55.0s"):
        await llm_mod.rate_limited_ainvoke(FakeRunnable(), "prompt")
    assert calls == 1


@pytest.mark.asyncio
async def test_429_retry_delay_under_20s_retries_without_extra_limiter_slots():
    calls = 0

    class FakeRunnable:
        async def ainvoke(self, *args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise _Fake429Error("429 RESOURCE_EXHAUSTED. Please retry in 0.05s.")
            return "ok"

    res = await llm_mod.rate_limited_ainvoke(FakeRunnable(), "prompt")
    assert res == "ok"
    assert calls == 2


@pytest.mark.asyncio
async def test_draft_failure_writes_failed_proposal_row():
    tid = uuid.uuid4()
    ticket_id = uuid.uuid4()
    state = {
        "identity_level": "verified",
        "tenant_id": tid,
        "tenant_name": "Acme",
        "ticket_id": ticket_id,
        "ticket_text": "Help",
        "language": "en",
        "issues": [{"category": "usage", "urgency": "low", "summary": "Help"}],
        "retrieved_results": {"0": []},
    }
    with (
        patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", new=AsyncMock(side_effect=RuntimeError("429"))),
        patch("graph.nodes.draft_agent_node.upsert_draft_proposal", new=AsyncMock()) as upsert_mock,
    ):
        out = await draft_agent_node(state)

    assert out["draft_results"][0]["status"] == "failed"
    assert upsert_mock.call_count == 1
    assert upsert_mock.call_args.kwargs["status"] == "failed"


@pytest.mark.asyncio
async def test_process_ticket_failure_retries_and_dead_letters(monkeypatch):
    monkeypatch.setenv("SERVICE_API_KEY", "phase4-svc-key")
    await db_pool.init_db_pool()
    tenant_id = None
    try:
        tenant_id = await create_tenant(name="Phase4Retry", slug=f"p4-{uuid.uuid4().hex[:8]}")
        ticket_id = await write_ticket("Retry me", tenant_id, "usage", "low")

        err = RuntimeError("429 RESOURCE_EXHAUSTED")
        setattr(err, "_triax_ticket_id", str(ticket_id))
        setattr(err, "_triax_failed_node", "draft_agent")

        app.state.graph = MagicMock()
        transport = httpx.ASGITransport(app=app)
        with patch("api.main.execute_graph", new=AsyncMock(side_effect=err)):
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                resp = await client.post(
                    "/tickets/process",
                    json={"tenant_id": str(tenant_id), "ticket_text": "Retry me"},
                    headers={"X-Service-Key": "phase4-svc-key"},
                )
        assert resp.status_code == 500
        body = resp.json()
        assert body["ticket_id"] == str(ticket_id)
        assert "draft_agent" in body["detail"]

        await mark_ticket_failed(ticket_id, tenant_id, "429 RESOURCE_EXHAUSTED")
        t_row = await db_pool.fetch_one("SELECT status, last_error FROM tickets WHERE id = %s", (ticket_id,))
        assert t_row["status"] == "failed"
        assert "429" in t_row["last_error"]

        # Enqueue a dedicated job and drive it through 3 failures -> dead_letter_jobs
        ikey = f"p4-dead-{uuid.uuid4().hex[:8]}"
        job_id = await enqueue_job(tenant_id, "process_ticket", ikey, {"ticket_text": "Retry me"}, max_attempts=3)
        assert job_id is not None

        for attempt in range(1, 4):
            claimed = await db_pool.fetch_one(
                "UPDATE jobs SET status = 'processing', attempts = attempts + 1 WHERE id = %s RETURNING *",
                (job_id,),
            )
            with patch("worker.execute_graph", new=AsyncMock(side_effect=RuntimeError("still 429"))):
                await process_one_job(MagicMock(), claimed)

        dl = await db_pool.fetch_one(
            "SELECT * FROM dead_letter_jobs WHERE tenant_id = %s AND idempotency_key = %s",
            (tenant_id, ikey),
        )
        assert dl is not None
        assert dl["attempts"] == 3

        # Now test retry -> success
        ikey_ok = f"p4-ok-{uuid.uuid4().hex[:8]}"
        job_ok = await enqueue_job(tenant_id, "process_ticket", ikey_ok, {"ticket_text": "Succeeds on retry"}, max_attempts=3)
        await db_pool.execute("UPDATE jobs SET run_after = now() - interval '1 second' WHERE id = %s", (job_ok,))
        claimed_ok = await db_pool.fetch_one(
            "UPDATE jobs SET status = 'processing', attempts = 1 WHERE id = %s RETURNING *",
            (job_ok,),
        )
        with patch("worker.execute_graph", new=AsyncMock(return_value={"ticket_id": str(ticket_id)})):
            await process_one_job(MagicMock(), claimed_ok)
        done_row = await db_pool.fetch_one("SELECT status FROM jobs WHERE id = %s", (job_ok,))
        assert done_row["status"] == "done"
    finally:
        if tenant_id is not None:
            await db_pool.execute("DELETE FROM dead_letter_jobs WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM jobs WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM tickets WHERE tenant_id = %s", (tenant_id,))
            await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tenant_id,))
        await db_pool.close_db_pool()
