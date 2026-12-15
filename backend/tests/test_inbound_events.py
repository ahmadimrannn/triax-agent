import asyncio
import os
import sys
import uuid
from unittest.mock import AsyncMock, patch

import pytest

from api.main import _sweep_pending_inbound_events
from tools import db_pool
from tools.database.inbound_events import (
    list_retryable_inbound_events,
    mark_inbound_event_failed,
    record_inbound_event,
)
from tools.database.jobs import claim_next_job, enqueue_job, fail_or_dead_letter_job


@pytest.mark.asyncio
async def test_inbound_events_dedup_sweep_and_max_attempts():
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    tenant_id = uuid.UUID(os.getenv("TENANT_ID", "ea452427-2c68-45a1-92f1-d7515e5d207f"))
    key1 = f"ev-dedup-{uuid.uuid4()}"
    key2 = f"ev-fail-{uuid.uuid4()}"
    payload = {
        "event_id": key1,
        "event": {"type": "message", "user": "U1", "text": "Hello", "ts": "1700000001.1", "channel": "C1"},
    }

    await db_pool.init_db_pool()
    try:
        # 1. Duplicate insert returns None on second call
        row1 = await record_inbound_event(tenant_id, "slack", key1, payload)
        assert row1 is not None
        assert await record_inbound_event(tenant_id, "slack", key1, payload) is None

        # 2. Pending row is swept once on startup
        with (
            patch("api.main.ticket_exists", new=AsyncMock(return_value=False)),
            patch("api.main.execute_normalized_ticket", new=AsyncMock()) as exec_mock,
        ):
            swept = await _sweep_pending_inbound_events(graph=object())
        assert swept >= 1
        assert exec_mock.call_count >= 1

        row_status = await db_pool.fetch_one(
            "SELECT status, attempts FROM inbound_events WHERE id = %s AND tenant_id = %s",
            (row1, tenant_id),
        )
        assert row_status["status"] == "done"

        # 3. Failing row stops being retryable after 3 attempts
        row2 = await record_inbound_event(tenant_id, "slack", key2, payload)
        assert row2 is not None
        for _ in range(3):
            await mark_inbound_event_failed(row2, tenant_id, "boom")

        retryable = await list_retryable_inbound_events(limit=100)
        assert all(r["id"] != row2 for r in retryable)
    finally:
        await db_pool.execute(
            "DELETE FROM inbound_events WHERE tenant_id = %s AND idempotency_key IN (%s, %s)",
            (tenant_id, key1, key2),
        )
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_jobs_queue_enqueue_claim_and_dead_letter():
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    tenant_id = uuid.UUID(os.getenv("TENANT_ID", "ea452427-2c68-45a1-92f1-d7515e5d207f"))
    idem_key = f"job-{uuid.uuid4()}"

    await db_pool.init_db_pool()
    try:
        jid = await enqueue_job(tenant_id, "inbound_ticket", idem_key, {"hello": "world"}, max_attempts=1)
        assert jid is not None
        # Duplicate idempotency key returns None
        assert await enqueue_job(tenant_id, "inbound_ticket", idem_key, {"hello": "world"}, max_attempts=1) is None

        claimed = await claim_next_job(["inbound_ticket"])
        assert claimed is not None
        assert claimed["id"] == jid

        outcome = await fail_or_dead_letter_job(jid, tenant_id, "forced error")
        assert outcome == "dead_letter"

        dl = await db_pool.fetch_one(
            "SELECT id, last_error FROM dead_letter_jobs WHERE tenant_id = %s AND idempotency_key = %s",
            (tenant_id, idem_key),
        )
        assert dl is not None
        assert "forced error" in dl["last_error"]
    finally:
        await db_pool.execute("DELETE FROM jobs WHERE tenant_id = %s AND idempotency_key = %s", (tenant_id, idem_key))
        await db_pool.execute("DELETE FROM dead_letter_jobs WHERE tenant_id = %s AND idempotency_key = %s", (tenant_id, idem_key))
        await db_pool.close_db_pool()
