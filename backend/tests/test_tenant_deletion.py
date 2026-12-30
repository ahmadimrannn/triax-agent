"""Deletion tests against an isolated synthetic schema and fake external stores."""

import os
from types import SimpleNamespace
from uuid import uuid4

import pytest

from services.deletion_inventory import GLOBAL_TABLES, OWNED_TABLES, TENANT_TABLES
from tools import db_pool


@pytest.mark.asyncio
async def test_isolated_schema_has_an_explicit_ownership_classification():
    await db_pool.init_db_pool()
    try:
        rows = await db_pool.fetch_all("""SELECT c.table_name, c.column_name FROM information_schema.columns c
            JOIN pg_catalog.pg_tables t ON t.schemaname = c.table_schema AND t.tablename = c.table_name
            WHERE c.table_schema = current_schema()""")
        columns = {}
        for row in rows:
            columns.setdefault(row["table_name"], set()).add(row["column_name"])
        classified = TENANT_TABLES | OWNED_TABLES.keys() | GLOBAL_TABLES.keys()
        assert set(columns) == set(classified), "Schema inventory is missing or has stale table decisions"
        assert all("tenant_id" in columns[table] for table in TENANT_TABLES)
        assert all(column in columns[table] for table, column in OWNED_TABLES.items())
        assert all("tenant_id" not in columns[table] for table in GLOBAL_TABLES if table != "tenant_deletion_log")
        assert "tenant_id" in columns["tenant_deletion_log"]
    finally:
        await db_pool.close_db_pool()


class FakeObjects:
    def __init__(self, keys, fail=False):
        self.keys = set(keys)
        self.fail = fail
        self.batches = []

    def list_objects_v2(self, Bucket, Prefix, MaxKeys, ContinuationToken=None):
        keys = sorted(key for key in self.keys if key.startswith(Prefix))
        start = int(ContinuationToken or 0)
        page = keys[start:start + MaxKeys]
        end = start + len(page)
        return {"Contents": [{"Key": key} for key in page], "IsTruncated": end < len(keys),
                **({"NextContinuationToken": str(end)} if end < len(keys) else {})}

    def delete_objects(self, Bucket, Delete):
        keys = [item["Key"] for item in Delete["Objects"]]
        self.batches.append(keys)
        if self.fail:
            return {"Errors": [{"Key": keys[0], "Code": "Denied"}]}
        self.keys.difference_update(keys)
        return {"Deleted": [{"Key": key} for key in keys]}


@pytest.mark.asyncio
async def test_object_cleanup_is_tenant_scoped_and_paginated():
    from uuid import uuid4
    from services.tenant_deletion_storage import delete_current_tenant_objects
    tenant, other = uuid4(), uuid4()
    a = {f"/tenants/{tenant}/docs/{i:04}" for i in range(1001)}
    b = {f"/tenants/{other}/docs/example"}
    client = FakeObjects(a | b)
    assert await delete_current_tenant_objects(client, "synthetic", tenant) == len(a)
    assert client.keys == b
    assert [len(batch) for batch in client.batches] == [1000, 1]
    assert await delete_current_tenant_objects(client, "synthetic", tenant) == 0


@pytest.mark.asyncio
async def test_object_cleanup_failure_leaves_other_tenant_and_is_retryable():
    from uuid import uuid4
    from services.tenant_deletion_storage import ObjectDeletionError, delete_current_tenant_objects
    tenant, other = uuid4(), uuid4()
    a = f"/tenants/{tenant}/docs/a"
    b = f"/tenants/{other}/docs/b"
    client = FakeObjects({a, b}, fail=True)
    with pytest.raises(ObjectDeletionError):
        await delete_current_tenant_objects(client, "synthetic", tenant)
    assert client.keys == {a, b}
    client.fail = False
    assert await delete_current_tenant_objects(client, "synthetic", tenant) == 1
    assert client.keys == {b}


class FakeTraces:
    def __init__(self, traces):
        self.traces = dict(traces)
        self.observations = self
        self.trace = self
        self.deleted = []

    def get_many(self, *, filter, **kwargs):
        import json
        tag = json.loads(filter)[0]["value"][0]
        data = [SimpleNamespace(trace_id=trace_id, tags=[owner])
                for trace_id, owner in self.traces.items() if owner == tag]
        return SimpleNamespace(data=data, meta=SimpleNamespace(cursor=None))

    def delete_multiple(self, *, trace_ids):
        self.deleted.extend(trace_ids)
        for trace_id in trace_ids:
            del self.traces[trace_id]


@pytest.mark.asyncio
async def test_operator_deletion_is_scoped_retryable_and_blocks_activity(monkeypatch):
    import httpx
    from api.main import app
    from integrations.gmail.poller import poll_once
    from scripts import delete_tenant as command
    from services.tenant_deletion import delete_tenant_data
    from services.tenant_deletion_storage import ObjectDeletionError
    from tools.database.admins import create_tenant_admin, get_admin_by_email
    from tools.database.tenants import create_tenant
    from utils.auth import create_access_token

    assert os.getenv("EVAL_MODE") == "1" and os.getenv("EVAL_FIXTURE_SCHEMA", "").startswith("eval_phase40_")
    monkeypatch.setenv("DASHBOARD_AUTH_SECRET", "test-auth-secret")
    monkeypatch.setenv("SERVICE_API_KEY", "service-secret-key")
    monkeypatch.setenv("SUPERADMIN_API_KEY", "super-secret-key")
    await db_pool.init_db_pool()
    original_init, original_close = db_pool.init_db_pool, db_pool.close_db_pool
    ids = []
    threads = []
    try:
        for label in ("A", "B"):
            ident = uuid4().hex
            tenant = await create_tenant(name=f"Deletion {label}", slug=f"deletion-{ident}")
            ids.append(tenant)
            thread = f"deletion-{ident}"
            threads.append(thread)
            await db_pool.execute("INSERT INTO tickets (tenant_id,body,thread_id) VALUES (%s,'synthetic',%s)", (tenant, thread))
            await db_pool.execute("INSERT INTO documents (tenant_id,title) VALUES (%s,'synthetic')", (tenant,))
            await db_pool.execute("INSERT INTO checkpoints (thread_id,checkpoint_id,checkpoint) VALUES (%s,'1','{}')", (thread,))
            await db_pool.execute("INSERT INTO checkpoint_blobs (thread_id,channel,version,type) VALUES (%s,'x','1','empty')", (thread,))
            await db_pool.execute("INSERT INTO checkpoint_writes (thread_id,checkpoint_id,task_id,idx,channel,blob) VALUES (%s,'1','task',0,'x',%s)", (thread, b'x'))
        a, b = ids
        keys = [f"/tenants/{tenant}/docs/example" for tenant in ids]
        objects = FakeObjects(keys)
        traces = FakeTraces({"trace-a":f"tenant:{a}", "trace-b":f"tenant:{b}"})

        plan = await delete_tenant_data(a, dry_run=True, drain_seconds=0, object_client=objects, trace_client=traces)
        assert plan["counts"]["database"]["tickets"] == 1
        assert plan["counts"]["database"]["checkpoints"] == 1
        assert plan["counts"]["objects"] == plan["counts"]["traces"] == 1
        assert (await db_pool.fetch_one("SELECT status FROM tenants WHERE id=%s", (a,)))["status"] == "active"
        assert objects.keys == set(keys) and not traces.deleted

        async def no_pool_change():
            pass
        monkeypatch.setattr(command.db_pool, "init_db_pool", no_pool_change)
        monkeypatch.setattr(command.db_pool, "close_db_pool", no_pool_change)
        with pytest.raises(ValueError):
            await command.run(a, "wrong", False, 0)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.request("DELETE", f"/tenants/{a}", headers={"X-Superadmin-Key":"super-secret-key"}, json={"confirm_name":"wrong"})
            assert response.status_code == 422
            email = f"deletion-{uuid4().hex}@example.com"
            await create_tenant_admin(a, email, "pw12345678", "Synthetic")
            token = create_access_token(await get_admin_by_email(email))
            objects.fail = True
            with pytest.raises(ObjectDeletionError):
                await delete_tenant_data(a, drain_seconds=0, object_client=objects, trace_client=traces)
            assert (await db_pool.fetch_one("SELECT status FROM tenants WHERE id=%s", (a,)))["status"] == "deleting"
            assert (await db_pool.fetch_one("SELECT count(*) AS n FROM tickets WHERE tenant_id=%s", (a,)))["n"] == 1
            assert (await client.get("/tickets", headers={"Authorization":f"Bearer {token}"})).status_code == 403
            response = await client.post("/tickets/process", headers={"X-Service-Key":"service-secret-key"}, json={"tenant_id":str(a), "ticket_text":"synthetic"})
            assert response.status_code == 403
            assert (await poll_once(a, None))["checked"] == 0

        objects.fail = False
        result = await delete_tenant_data(a, drain_seconds=0, object_client=objects, trace_client=traces)
        assert result["status"] == "completed"
        assert await db_pool.fetch_one("SELECT id FROM tenants WHERE id=%s", (a,)) is None
        assert await db_pool.fetch_one("SELECT id FROM tenants WHERE id=%s", (b,)) is not None
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            assert (await db_pool.fetch_one(f"SELECT count(*) AS n FROM {table} WHERE thread_id=%s", (threads[0],)))["n"] == 0
            assert (await db_pool.fetch_one(f"SELECT count(*) AS n FROM {table} WHERE thread_id=%s", (threads[1],)))["n"] == 1
        assert objects.keys == {keys[1]} and traces.deleted == ["trace-a"]
        assert traces.traces == {"trace-b":f"tenant:{b}"}
        assert (await delete_tenant_data(a, drain_seconds=0, object_client=objects, trace_client=traces))["status"] == "completed"
    finally:
        # Only synthetic IDs created above are touched, in the dedicated fixture schema.
        for thread in threads:
            for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                await db_pool.execute(f"DELETE FROM {table} WHERE thread_id=%s", (thread,))
        for tenant in ids:
            for table in ("tenant_admins", "documents", "tickets", "tenant_deletion_log"):
                await db_pool.execute(f"DELETE FROM {table} WHERE tenant_id=%s", (tenant,))
            await db_pool.execute("DELETE FROM tenants WHERE id=%s", (tenant,))
        monkeypatch.setattr(db_pool, "init_db_pool", original_init)
        monkeypatch.setattr(db_pool, "close_db_pool", original_close)
        await db_pool.close_db_pool()
