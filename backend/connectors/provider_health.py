"""Connector health probes and safe recovery of held conversation turns."""
from uuid import UUID
from datetime import datetime, timezone
import aiohttp
from connectors.commerce_clients import ShopifyReadClient, StripeReadClient
from connectors.provider_tokens import access_token, restricted_stripe_key, ship24_api_key, ProviderAuthError
from connectors.hubspot_clients import HubSpotReadClient
from connectors.commerce_clients import _json
from tools import db_pool
from tools.database.jobs import enqueue_job


async def queue_health_checks():
    rows = await db_pool.fetch_all("""SELECT id, tenant_id FROM connector_configs c WHERE enabled AND EXISTS (SELECT 1 FROM tenants t WHERE t.id=c.tenant_id AND t.status='active') AND kind IN ('shopify', 'stripe', 'hubspot', 'ship24')
        AND (health_checked_at IS NULL OR health_checked_at < now() - interval '1 day')""")
    for row in rows:
        await enqueue_job(row["tenant_id"], "connector_health", f"connector-health:{row['id']}:{__import__('datetime').date.today().isoformat()}",
                          {"connector_id": str(row["id"])})


async def health_check(tenant_id, connector_id):
    row = await db_pool.fetch_one("SELECT kind, config, health_generation FROM connector_configs WHERE tenant_id = %s AND id = %s AND enabled AND kind IN ('shopify', 'stripe', 'hubspot', 'ship24')", (tenant_id, connector_id))
    if not row:
        return
    try:
        import asyncio
        if row["kind"] == "shopify":
            token = await access_token(tenant_id, connector_id, "shopify")
            await asyncio.wait_for(ShopifyReadClient(row["config"]["shop"], token).health(), timeout=4)
        elif row["kind"] == "stripe":
            key = await restricted_stripe_key(tenant_id, connector_id)
            await asyncio.wait_for(StripeReadClient(key).health(), timeout=4)
        elif row["kind"] == "hubspot":
            token = await access_token(tenant_id, connector_id, "hubspot")
            await asyncio.wait_for(HubSpotReadClient(token).contact_properties(), timeout=4)
        else:
            key = await ship24_api_key(tenant_id, connector_id)
            async with aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=4)) as session:
                async with session.get("https://api.ship24.com/public/v1/quotas", headers={"Authorization": "Bearer " + key}, allow_redirects=False) as response:
                    await _json(response)
    except (ProviderAuthError, aiohttp.ClientResponseError) as exc:
        health = "unhealthy" if isinstance(exc, ProviderAuthError) or getattr(exc, "status", 0) in {401, 403} else "degraded"
        await db_pool.execute("UPDATE connector_configs SET health = %s, health_checked_at = now() WHERE tenant_id = %s AND id = %s AND health_generation = %s", (health, tenant_id, connector_id, row["health_generation"]))
        raise RuntimeError("Connector health check failed") from None
    except Exception:
        await db_pool.execute("UPDATE connector_configs SET health = 'degraded', health_checked_at = now() WHERE tenant_id = %s AND id = %s AND health_generation = %s AND health <> 'unhealthy'", (tenant_id, connector_id, row["health_generation"]))
        raise RuntimeError("Connector health check failed") from None
    await mark_healthy(tenant_id, connector_id, expected_generation=row["health_generation"])


async def mark_healthy(tenant_id, connector_id, *, allow_unhealthy=True, expected_generation=None):
    async with db_pool.get_db_connection() as conn, conn.transaction():
        updated = await conn.execute("""UPDATE connector_configs SET health = 'healthy', health_checked_at = now()
            WHERE tenant_id = %s AND id = %s AND enabled AND health <> 'healthy' AND (%s OR health <> 'unhealthy')
              AND (%s::bigint IS NULL OR health_generation = %s) RETURNING id""",
            (tenant_id, connector_id, allow_unhealthy, expected_generation, expected_generation))
        if not await updated.fetchone():
            await conn.execute("UPDATE connector_configs SET health_checked_at = now() WHERE tenant_id = %s AND id = %s AND enabled AND health = 'healthy' AND (%s::bigint IS NULL OR health_generation = %s)", (tenant_id, connector_id, expected_generation, expected_generation))
            return
        await conn.execute("""INSERT INTO jobs (tenant_id, job_type, idempotency_key, payload, status, max_attempts, run_after)
            SELECT tenant_id, 'connector_recover', 'connector-recover:' || id::text || ':' || gen_random_uuid()::text,
                   jsonb_build_object('ticket_id', id, 'connector_id', connector_hold_id), 'pending', 3,
                   CASE WHEN connector_recovery_attempts >= 3 AND connector_recovery_window_started > now() - interval '1 hour'
                        THEN connector_recovery_window_started + interval '1 hour' ELSE now() END
            FROM tickets WHERE tenant_id = %s AND status = 'held_connector' AND connector_hold_id = %s
            ON CONFLICT (tenant_id, idempotency_key) DO NOTHING""", (tenant_id, connector_id))


async def recover_ticket(graph, tenant_id, payload):
    ticket_id, connector_id = UUID(payload["ticket_id"]), UUID(payload["connector_id"])
    async with db_pool.get_db_connection() as conn, conn.transaction():
        result = await conn.execute("""SELECT t.active_turn_id, v.revision, v.checkpoint_thread_id
            FROM tickets t JOIN conversation_turns v ON v.id = t.active_turn_id AND v.ticket_id = t.id
            JOIN connector_configs c ON c.id = t.connector_hold_id AND c.tenant_id = t.tenant_id
            WHERE t.tenant_id = %s AND t.id = %s AND t.status = 'held_connector' AND c.id = %s
              AND c.health = 'healthy' AND v.status = 'draft_pending'
              AND (v.review_lease_until IS NULL OR v.review_lease_until <= now()) FOR UPDATE OF t, v""",
              (tenant_id, ticket_id, connector_id))
        row = await result.fetchone()
        if not row:
            pending = await conn.execute("SELECT 1 FROM tickets WHERE tenant_id = %s AND id = %s AND status = 'held_connector' AND connector_hold_id = %s", (tenant_id, ticket_id, connector_id))
            if await pending.fetchone():
                raise RuntimeError("Connector recovery waits for active review")
            return
        revision = row["revision"] + 1
        await conn.execute("UPDATE conversation_turns SET revision = %s, status = 'open', draft_hash = NULL WHERE id = %s", (revision, row["active_turn_id"]))
        await conn.execute("""UPDATE tickets SET status = 'open', connector_hold_reason = NULL, connector_hold_id = NULL,
            connector_recovery_attempts = CASE WHEN connector_recovery_window_started IS NULL OR connector_recovery_window_started <= now() - interval '1 hour' THEN 1 ELSE connector_recovery_attempts + 1 END,
            connector_recovery_window_started = CASE WHEN connector_recovery_window_started IS NULL OR connector_recovery_window_started <= now() - interval '1 hour' THEN now() ELSE connector_recovery_window_started END
            WHERE tenant_id = %s AND id = %s""", (tenant_id, ticket_id))
    config = {"configurable": {"thread_id": row["checkpoint_thread_id"]}}
    try:
        await graph.aupdate_state(config, {"turn_revision": revision, "connector_holds": [], "connector_context": {},
                                             "draft_results": [], "gate_decision": {}, "human_review_reason": ""}, as_node="identity")
        await graph.ainvoke(None, config)
    except Exception:
        async with db_pool.get_db_connection() as conn, conn.transaction():
            result = await conn.execute("""UPDATE conversation_turns SET status = 'draft_pending' WHERE id = %s
                AND revision = %s AND status = 'open'
                AND NOT EXISTS (SELECT 1 FROM conversation_turn_claims WHERE turn_id = %s) RETURNING id""",
                (row["active_turn_id"], revision, row["active_turn_id"]))
            if await result.fetchone():
                await conn.execute("UPDATE tickets SET status = 'held_connector', connector_hold_id = %s, connector_hold_reason = 'Connector recovery failed' WHERE tenant_id = %s AND id = %s AND active_turn_id = %s", (connector_id, tenant_id, ticket_id, row["active_turn_id"]))
        raise


async def queue_health_probe(tenant_id, connector_id):
    minute = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    await enqueue_job(tenant_id, "connector_health", f"connector-probe:{connector_id}:{minute}",
                      {"connector_id": str(connector_id)})
