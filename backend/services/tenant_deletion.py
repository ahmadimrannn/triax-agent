"""Operator-run workspace cleanup. Operators must stop tenant activity first."""
import asyncio
import json
import logging
import os
from uuid import UUID

import boto3
from psycopg import sql
from psycopg.types.json import Jsonb
from tools import db_pool
from services.deletion_inventory import TENANT_TABLES, OWNED_TABLES, GLOBAL_TABLES
from services.tenant_deletion_storage import list_current_tenant_objects, delete_current_tenant_objects

logger = logging.getLogger(__name__)
BUCKET = "triax-tenant-docs"
DELETE_ORDER = (
    "connector_call_audit", "connector_post_approvals", "connector_runtime_state", "crm_writebacks",
    "crm_vip_cache", "tracking_cache", "customer_merges", "customer_identifiers", "outbound_log",
    "token_usage_log", "issue_decisions", "ticket_send_claims", "slack_review_messages", "proposals",
    "ticket_issues", "conversation_messages", "conversation_turn_claims", "conversation_turns",
    "inbound_events", "jobs", "dead_letter_jobs", "safety_send_attempts", "inbound_safety_buckets",
    "tickets", "customers", "document_chunks", "documents", "integration_resources", "oauth_states",
    "integrations", "connector_configs", "connector_tenant_keys", "approved_qa", "eval_runs",
    "tenant_admins", "tenant_templates",
)
CHECKPOINTS = ("checkpoint_writes", "checkpoint_blobs", "checkpoints")

class DeletionError(RuntimeError):
    pass

def _r2_client():
    if not all(os.getenv(k) for k in ("R2_ENDPOINT_URL", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")):
        raise DeletionError("Object storage is not configured")
    return boto3.client("s3", endpoint_url=os.environ["R2_ENDPOINT_URL"], aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"], aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"], region_name="auto")

def _trace_client():
    if not all(os.getenv(k) for k in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY")):
        raise DeletionError("Trace provider is not configured")
    from config.langfuse_config.handler import langfuse
    return langfuse.api

def list_tenant_traces(api, tenant_id: UUID) -> list[str]:
    tag = f"tenant:{tenant_id}"
    filter_value = json.dumps([{"type":"arrayOptions", "column":"tags", "operator":"all of", "value":[tag]}])
    cursor, seen, ids = None, set(), set()
    while True:
        response = api.observations.get_many(fields="core,trace_context", limit=1000, cursor=cursor, filter=filter_value)
        for row in response.data:
            if tag not in (row.tags or []):
                raise DeletionError("Trace provider returned a result without the required tenant tag")
            if row.trace_id:
                ids.add(row.trace_id)
        cursor = response.meta.cursor
        if not cursor:
            return sorted(ids)
        if cursor in seen:
            raise DeletionError("Trace pagination did not advance")
        seen.add(cursor)

async def _threads(tenant_id):
    rows = await db_pool.fetch_all("""SELECT thread_id AS thread FROM tickets WHERE tenant_id = %s AND thread_id IS NOT NULL
        UNION SELECT v.checkpoint_thread_id FROM conversation_turns v JOIN tickets t ON t.id = v.ticket_id
        WHERE t.tenant_id = %s AND v.checkpoint_thread_id IS NOT NULL""", (tenant_id, tenant_id))
    threads = [r["thread"] for r in rows if r["thread"]]
    if threads:
        shared = await db_pool.fetch_one("""SELECT 1 FROM tickets t LEFT JOIN conversation_turns v ON v.ticket_id=t.id
            WHERE t.tenant_id <> %s AND (t.thread_id = ANY(%s) OR v.checkpoint_thread_id = ANY(%s)) LIMIT 1""", (tenant_id, threads, threads))
        if shared:
            raise DeletionError("A checkpoint thread is shared with another workspace")
    return threads

async def _schema_check():
    rows = await db_pool.fetch_all("SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname=current_schema()")
    expected = set(TENANT_TABLES) | set(OWNED_TABLES) | set(GLOBAL_TABLES)
    if {row["tablename"] for row in rows} != expected:
        raise DeletionError("Database schema does not match the deletion inventory")
    if set(DELETE_ORDER) | set(CHECKPOINTS) | {"tenants"} != set(TENANT_TABLES) | set(OWNED_TABLES):
        raise DeletionError("Deletion order does not cover the inventory")

def _predicate(table, tenant_id, threads):
    if table in CHECKPOINTS:
        return sql.SQL("thread_id = ANY(%s)"), (threads,)
    if table == "tenants":
        return sql.SQL("id = %s"), (tenant_id,)
    if table == "outbound_log" or table == "ticket_issues" or table == "conversation_turns":
        return sql.SQL("ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)"), (tenant_id,)
    if table == "conversation_turn_claims":
        return sql.SQL("turn_id IN (SELECT v.id FROM conversation_turns v JOIN tickets t ON t.id=v.ticket_id WHERE t.tenant_id = %s)"), (tenant_id,)
    return sql.SQL("tenant_id = %s"), (tenant_id,)

async def _counts(conn, tenant_id, threads):
    counts = {}
    for table in (*DELETE_ORDER, *CHECKPOINTS, "tenants"):
        pred, params = _predicate(table, tenant_id, threads)
        result = await conn.execute(sql.SQL("SELECT count(*) AS n FROM {} WHERE ").format(sql.Identifier(table)) + pred, params)
        counts[table] = (await result.fetchone())["n"]
    return counts

async def delete_tenant_data(tenant_id: UUID, dry_run: bool = False, drain_seconds: int = 60, *, requested_by_role: str = "operator", object_client=None, trace_client=None):
    if not isinstance(tenant_id, UUID) or not 0 <= drain_seconds <= 3600 or requested_by_role not in {"operator", "superadmin"}:
        raise ValueError("Invalid deletion request")
    await _schema_check()
    tenant = await db_pool.fetch_one("SELECT id, status FROM tenants WHERE id=%s", (tenant_id,))
    if not tenant:
        prior = await db_pool.fetch_one("SELECT status, store_counts FROM tenant_deletion_log WHERE tenant_id=%s", (tenant_id,))
        if prior and prior["status"] == "completed":
            return {"status":"completed", "counts":prior["store_counts"]}
        raise DeletionError("Workspace not found")
    try:
        objects = object_client or _r2_client()
        traces = trace_client or _trace_client()
        threads = await _threads(tenant_id)
        async with db_pool.get_db_connection() as conn:
            counts = await _counts(conn, tenant_id, threads)
        r2_keys = await asyncio.to_thread(list_current_tenant_objects, objects, BUCKET, tenant_id)
        trace_ids = await asyncio.to_thread(list_tenant_traces, traces, tenant_id)
    except Exception:
        if not dry_run:
            async with db_pool.get_db_connection() as conn, conn.transaction():
                await conn.execute("UPDATE tenants SET status='deleting' WHERE id=%s", (tenant_id,))
                await conn.execute("""INSERT INTO tenant_deletion_log (tenant_id, requested_by_role, status)
                    VALUES (%s,%s,'failed') ON CONFLICT (tenant_id) DO UPDATE SET status='failed'""", (tenant_id, requested_by_role))
        raise
    plan = {"database":counts, "objects":len(r2_keys), "traces":len(trace_ids),
            "store_status":{"database":"pending", "objects":"pending", "matched_traces":"pending"}}
    logger.info("Workspace deletion preflight | tenant_id=%s counts=%s", tenant_id, json.dumps(plan))
    print(json.dumps({"status": "plan", "tenant_id": str(tenant_id), "counts": plan}))
    if dry_run:
        return {"status":"dry_run", "counts":plan}
    async with db_pool.get_db_connection() as conn, conn.transaction():
        await conn.execute("UPDATE tenants SET status='deleting' WHERE id=%s", (tenant_id,))
        await conn.execute("""INSERT INTO tenant_deletion_log (tenant_id, requested_by_role, status, store_counts)
            VALUES (%s,%s,'deleting',%s) ON CONFLICT (tenant_id) DO UPDATE SET status='deleting', store_counts=EXCLUDED.store_counts""", (tenant_id, requested_by_role, Jsonb(plan)))
    try:
        await asyncio.sleep(drain_seconds)
        sending = await db_pool.fetch_one("""SELECT EXISTS(SELECT 1 FROM conversation_turns v JOIN tickets t ON t.id=v.ticket_id WHERE t.tenant_id=%s AND v.status='sending') AS present""", (tenant_id,))
        await db_pool.execute("UPDATE tenant_deletion_log SET sending_seen_after_drain=sending_seen_after_drain OR %s WHERE tenant_id=%s", (bool(sending["present"]), tenant_id))
        # Existing Slack revocation is best effort. Google revocation can affect shared project grants.
        rows = await db_pool.fetch_all("SELECT id FROM integrations WHERE tenant_id=%s AND provider='slack' AND status='active'", (tenant_id,))
        if rows:
            from integrations.slack.client import get_slack_client
            for row in rows:
                try:
                    await get_slack_client().auth_revoke(row["id"])
                except Exception:
                    logger.warning("Slack revocation failed during workspace deletion")
        gmail_rows = await db_pool.fetch_all("SELECT external_account_id FROM integrations WHERE tenant_id=%s AND provider='gmail' AND status='active'", (tenant_id,))
        for gmail in gmail_rows:
            try:
                shared = await db_pool.fetch_one("SELECT 1 FROM integrations WHERE tenant_id<>%s AND provider='gmail' AND external_account_id=%s AND status='active' LIMIT 1", (tenant_id, gmail["external_account_id"]))
                if shared:
                    logger.warning("Gmail revocation skipped because another workspace uses the account")
                    continue
                from tools.database.integrations import get_integration
                integration = await get_integration(tenant_id, "gmail")
                token = (integration.get("credentials") or {}).get("refresh_token")
                if token:
                    import aiohttp
                    async with aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=10)) as session:
                        async with session.post("https://oauth2.googleapis.com/revoke", data={"token": token}, allow_redirects=False) as response:
                            if response.status != 200:
                                logger.warning("Gmail token revocation was not confirmed")
            except Exception:
                logger.warning("Gmail token revocation failed during workspace deletion")
        threads = await _threads(tenant_id)
        object_count = await delete_current_tenant_objects(objects, BUCKET, tenant_id)
        plan["objects_deleted"] = object_count
        plan["store_status"]["objects"] = "completed"
        await db_pool.execute("UPDATE tenant_deletion_log SET store_counts=%s WHERE tenant_id=%s", (Jsonb(plan), tenant_id))
        trace_ids = await asyncio.to_thread(list_tenant_traces, traces, tenant_id)
        for start in range(0, len(trace_ids), 1000):
            await asyncio.to_thread(traces.trace.delete_multiple, trace_ids=trace_ids[start:start+1000])
        plan["traces_deleted"] = len(trace_ids)
        plan["store_status"]["matched_traces"] = "completed"
        await db_pool.execute("UPDATE tenant_deletion_log SET store_counts=%s WHERE tenant_id=%s", (Jsonb(plan), tenant_id))
        async with db_pool.get_db_connection() as conn, conn.transaction():
            await conn.execute("UPDATE customers SET merged_into_id=NULL WHERE tenant_id=%s", (tenant_id,))
            for table in (*CHECKPOINTS, *DELETE_ORDER, "tenants"):
                pred, params = _predicate(table, tenant_id, threads)
                await conn.execute(sql.SQL("DELETE FROM {} WHERE ").format(sql.Identifier(table)) + pred, params)
            remaining = await _counts(conn, tenant_id, threads)
            if any(remaining.values()):
                raise DeletionError("Database verification found remaining workspace records")
            object_count += await delete_current_tenant_objects(objects, BUCKET, tenant_id)
            plan["objects_deleted"] = object_count
            plan["traces_deleted"] = len(trace_ids)
            plan["store_status"] = {"database": "completed", "objects": "completed", "matched_traces": "completed"}
            await conn.execute("UPDATE tenant_deletion_log SET status='completed', completed_at=now(), store_counts=%s WHERE tenant_id=%s", (Jsonb(plan), tenant_id))
        return {"status":"completed", "counts":plan}
    except Exception:
        await db_pool.execute("UPDATE tenant_deletion_log SET status='failed', store_counts=%s WHERE tenant_id=%s", (Jsonb(plan), tenant_id))
        raise

async def prepare_operator_deletion(tenant_id: UUID, confirm_name: str, role: str = "superadmin"):
    await _schema_check()
    async with db_pool.get_db_connection() as conn, conn.transaction():
        result = await conn.execute("SELECT name FROM tenants WHERE id=%s FOR UPDATE", (tenant_id,))
        row = await result.fetchone()
        if not row:
            raise DeletionError("Workspace not found")
        if row["name"] != confirm_name:
            raise ValueError("Workspace name does not match")
        await conn.execute("UPDATE tenants SET status='deleting' WHERE id=%s", (tenant_id,))
        await conn.execute("""INSERT INTO tenant_deletion_log (tenant_id, requested_by_role, status)
            VALUES (%s,%s,'deleting') ON CONFLICT (tenant_id) DO UPDATE SET status='deleting'""", (tenant_id, role))

async def run_background_deletion(tenant_id: UUID):
    try:
        await delete_tenant_data(tenant_id, requested_by_role="superadmin")
    except Exception as exc:
        logger.error("Workspace deletion failed; operator retry required | tenant_id=%s error_type=%s", tenant_id, type(exc).__name__)
        try:
            await db_pool.execute("UPDATE tenant_deletion_log SET status='failed' WHERE tenant_id=%s", (tenant_id,))
        except Exception:
            logger.error("Workspace deletion audit update failed | tenant_id=%s", tenant_id)
