import logging
from typing import Any
from uuid import UUID

from psycopg.types.json import Json

from tools import db_pool
from utils.resilience import with_resilience

logger = logging.getLogger(__name__)


@with_resilience()
async def record_inbound_event(
    tenant_id: UUID,
    source: str,
    idempotency_key: str,
    payload: dict[str, Any],
) -> UUID | None:
    """
    Insert a pending inbound event row scoped by (tenant_id, source, idempotency_key).
    Returns the new row id, or None if this event was already recorded.
    """
    row = await db_pool.fetch_one(
        """
        INSERT INTO inbound_events (tenant_id, source, idempotency_key, payload, status)
        VALUES (%s, %s, %s, %s, 'pending')
        ON CONFLICT (tenant_id, source, idempotency_key) DO NOTHING
        RETURNING id
        """,
        (tenant_id, source, idempotency_key, Json(payload)),
    )
    return row["id"] if row else None


@with_resilience()
async def mark_inbound_event_done(event_row_id: UUID, tenant_id: UUID) -> None:
    """Mark an inbound event as done and increment attempts."""
    await db_pool.execute(
        """
        UPDATE inbound_events
        SET status = 'done',
            attempts = attempts + 1,
            last_error = NULL
        WHERE id = %s AND tenant_id = %s
        """,
        (event_row_id, tenant_id),
    )


@with_resilience()
async def mark_inbound_event_failed(event_row_id: UUID, tenant_id: UUID, error_msg: str) -> None:
    """Mark an inbound event as failed, increment attempts, and record last_error."""
    await db_pool.execute(
        """
        UPDATE inbound_events
        SET status = 'failed',
            attempts = attempts + 1,
            last_error = %s
        WHERE id = %s AND tenant_id = %s
        """,
        (error_msg[:1000], event_row_id, tenant_id),
    )


@with_resilience()
async def list_retryable_inbound_events(limit: int = 50) -> list[dict[str, Any]]:
    """Fetch pending or retryable failed inbound events (attempts < 3) for startup sweep."""
    return await db_pool.fetch_all(
        """
        SELECT id, tenant_id, source, idempotency_key, payload, status, attempts
        FROM inbound_events e
        WHERE tenant_id IS NOT NULL
          AND EXISTS (SELECT 1 FROM tenants t WHERE t.id=e.tenant_id AND t.status='active')
          AND (status = 'pending' OR (status = 'failed' AND attempts < 3))
        ORDER BY created_at ASC
        LIMIT %s
        """,
        (limit,),
    )


async def record_slack_message_event_and_job(
    *,
    tenant_id: UUID,
    integration_id: UUID,
    team_id: str,
    channel_id: str,
    ts: str,
    user_id: str,
    text: str,
    safety_flags: list[str] | None = None,
    thread_ts: str | None = None,
    event_ts: str | None = None,
    excluded_reason: str | None = None,
) -> bool:
    """
    Write the Slack inbound dedupe row and the slack_message job row in one transaction.
    Returns True when both rows were written, False when this event was already seen.
    """
    dedupe_key = f"{team_id}:{channel_id}:{event_ts or ts}"
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO inbound_events (
                        tenant_id, source, idempotency_key, payload, status,
                        integration_id, dedupe_key
                    )
                    VALUES (%s, 'slack', %s, %s, 'done', %s, %s)
                    ON CONFLICT DO NOTHING
                    RETURNING id
                    """,
                    (tenant_id, dedupe_key, Json({}), integration_id, dedupe_key),
                )
                dedupe_row = await cur.fetchone()
                if not dedupe_row:
                    return False

                job_payload = {
                    "integration_id": str(integration_id),
                    "tenant_id": str(tenant_id),
                    "team_id": team_id,
                    "channel_id": channel_id,
                    "ts": ts,
                    "user": user_id,
                    "text": text,
                }
                if safety_flags:
                    job_payload["safety_flags"] = safety_flags
                if thread_ts:
                    job_payload["thread_ts"] = thread_ts
                if event_ts:
                    job_payload["event_ts"] = event_ts
                if excluded_reason:
                    job_payload["excluded_reason"] = excluded_reason
                await cur.execute(
                    """
                    INSERT INTO jobs (
                        tenant_id, job_type, idempotency_key, payload, status, max_attempts
                    )
                    VALUES (%s, 'slack_message', %s, %s, 'pending', 3)
                    ON CONFLICT (tenant_id, idempotency_key) DO NOTHING
                    """,
                    (tenant_id, f"slack_message:{dedupe_key}", Json(job_payload)),
                )
                return True
