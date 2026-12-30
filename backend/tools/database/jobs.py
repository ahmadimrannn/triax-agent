import logging
from typing import Any
from uuid import UUID

from psycopg.types.json import Json

from tools import db_pool
from utils.resilience import with_resilience

logger = logging.getLogger(__name__)


@with_resilience()
async def enqueue_job(
    tenant_id: UUID,
    job_type: str,
    idempotency_key: str,
    payload: dict[str, Any],
    max_attempts: int = 3,
) -> UUID | None:
    """Enqueue a durable job scoped by (tenant_id, idempotency_key). Returns job id or None if duplicate."""
    row = await db_pool.fetch_one(
        """
        INSERT INTO jobs (tenant_id, job_type, idempotency_key, payload, status, max_attempts)
        SELECT id, %s, %s, %s, 'pending', %s FROM tenants WHERE id=%s AND status='active'
        ON CONFLICT (tenant_id, idempotency_key) DO NOTHING
        RETURNING id
        """,
        (job_type, idempotency_key, Json(payload), max_attempts, tenant_id),
    )
    return row["id"] if row else None


@with_resilience()
async def claim_next_job(job_types: list[str] | None = None) -> dict[str, Any] | None:
    """Claim one due job atomically using FOR UPDATE SKIP LOCKED."""
    type_filter = ""
    params: list[Any] = []
    if job_types:
        type_filter = "AND job_type = ANY(%s)"
        params.append(job_types)

    return await db_pool.fetch_one(
        f"""
        WITH next_job AS (
            SELECT id, tenant_id
            FROM jobs j
            WHERE tenant_id IS NOT NULL
              AND EXISTS (SELECT 1 FROM tenants t WHERE t.id = j.tenant_id AND t.status = 'active')
              AND (status = 'pending' OR (status = 'failed' AND attempts < max_attempts))
              AND run_after <= now()
              {type_filter}
            ORDER BY run_after ASC, created_at ASC
            LIMIT 1
            FOR UPDATE SKIP LOCKED
        )
        UPDATE jobs j
        SET status = 'processing',
            attempts = j.attempts + 1,
            updated_at = now()
        FROM next_job
        WHERE j.id = next_job.id AND j.tenant_id = next_job.tenant_id
        RETURNING j.id, j.tenant_id, j.job_type, j.idempotency_key, j.payload, j.attempts, j.max_attempts
        """,
        tuple(params),
    )


@with_resilience()
async def requeue_job_after_rate_limit(job_id: UUID, tenant_id: UUID, delay_seconds: int) -> None:
    """Requeue a job after a Slack 429 without counting the attempt against max_attempts."""
    delay = max(1, int(delay_seconds))
    await db_pool.execute(
        """
        UPDATE jobs
        SET status = 'pending',
            attempts = GREATEST(attempts - 1, 0),
            run_after = now() + (%s || ' seconds')::interval,
            last_error = 'Slack rate limited; requeued',
            updated_at = now()
        WHERE id = %s AND tenant_id = %s
        """,
        (str(delay), job_id, tenant_id),
    )


@with_resilience()
async def mark_job_done(job_id: UUID, tenant_id: UUID) -> None:
    """Mark a claimed job as done."""
    await db_pool.execute(
        """
        UPDATE jobs
        SET status = 'done',
            last_error = NULL,
            updated_at = now()
        WHERE id = %s AND tenant_id = %s
        """,
        (job_id, tenant_id),
    )


@with_resilience()
async def dead_letter_job(job_id: UUID, tenant_id: UUID, error_msg: str) -> None:
    """Atomically move a permanently failed job to the dead letter table."""
    await db_pool.execute(
        """WITH removed AS (
            DELETE FROM jobs WHERE id = %s AND tenant_id = %s
            RETURNING tenant_id, id, job_type, idempotency_key, payload, attempts
        )
        INSERT INTO dead_letter_jobs
            (tenant_id, original_job_id, job_type, idempotency_key, payload, attempts, last_error)
        SELECT tenant_id, id, job_type, idempotency_key, payload, attempts, %s FROM removed""",
        (job_id, tenant_id, error_msg[:1000]),
    )


@with_resilience()
async def fail_or_dead_letter_job(
    job_id: UUID,
    tenant_id: UUID,
    error_msg: str,
) -> str:
    """
    Record job failure with exponential backoff. Moves to dead_letter_jobs if attempts >= max_attempts.
    Returns 'dead_letter' or 'retry'.
    """
    row = await db_pool.fetch_one(
        """
        SELECT id, tenant_id, job_type, idempotency_key, payload, attempts, max_attempts
        FROM jobs
        WHERE id = %s AND tenant_id = %s
        """,
        (job_id, tenant_id),
    )
    if not row:
        return "missing"

    if row["attempts"] >= row["max_attempts"]:
        await db_pool.execute(
            """
            INSERT INTO dead_letter_jobs (
                tenant_id, original_job_id, job_type, idempotency_key, payload, attempts, last_error
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                tenant_id,
                job_id,
                row["job_type"],
                row["idempotency_key"],
                Json(row["payload"]),
                row["attempts"],
                error_msg[:1000],
            ),
        )
        await db_pool.execute(
            "DELETE FROM jobs WHERE id = %s AND tenant_id = %s",
            (job_id, tenant_id),
        )
        return "dead_letter"

    backoff_seconds = min(300, 5 * (2 ** max(0, row["attempts"] - 1)))
    await db_pool.execute(
        """
        UPDATE jobs
        SET status = 'failed',
            last_error = %s,
            run_after = now() + (%s || ' seconds')::interval,
            updated_at = now()
        WHERE id = %s AND tenant_id = %s
        """,
        (error_msg[:1000], str(backoff_seconds), job_id, tenant_id),
    )
    return "retry"
