"""Tenant-scoped advancement of pinned procedure runs."""

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from psycopg.types.json import Jsonb

from procedures.executor import ProcedureError, ReadOperation, RunState, execute_step
from procedures.models import Procedure
from tools import db_pool


async def create_run(tenant_id: Any, ticket_id: Any, issue_id: str, thread_id: str,
                     version_id: Any) -> dict:
    """Pin a single published version to a ticket issue for one graph thread."""
    if not issue_id or not thread_id:
        raise ProcedureError("Issue and thread are required")
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """INSERT INTO procedure_runs
                           (tenant_id, ticket_id, issue_id, procedure_version_id, status, current_step_id, thread_id)
                       SELECT %s, t.id, %s, v.id, 'running', v.definition_json->>'start_step_id', %s
                       FROM tickets t JOIN procedure_versions v ON v.tenant_id = t.tenant_id
                       WHERE t.tenant_id = %s AND t.id = %s AND v.id = %s
                         AND v.status = 'published' AND coalesce(v.definition_json->>'start_step_id', '') <> ''
                       ON CONFLICT (tenant_id, ticket_id, thread_id, issue_id) DO NOTHING
                       RETURNING id, procedure_version_id, status""",
                    (tenant_id, issue_id, thread_id, tenant_id, ticket_id, version_id),
                )
                row = await cur.fetchone()
                if row:
                    return row
                await cur.execute(
                    """SELECT id, procedure_version_id, status FROM procedure_runs
                       WHERE tenant_id = %s AND ticket_id = %s AND thread_id = %s AND issue_id = %s""",
                    (tenant_id, ticket_id, thread_id, issue_id),
                )
                row = await cur.fetchone()
                if not row:
                    raise ProcedureError("Published procedure or ticket not found")
                return row


async def advance_run(tenant_id: Any, run_id: Any, *, read: ReadOperation,
                      answer_kind: str | None = None, answer_value: Any = None,
                      is_test_run: bool = False, customer_wait_days: int = 3) -> dict:
    """Claim briefly, perform a read outside the transaction, then save atomically.

    A stale worker cannot commit after its lease expires. Only read callbacks are
    permitted; action proposals require a separate atomic integration.
    """
    if isinstance(customer_wait_days, bool) or not isinstance(customer_wait_days, int) or not 1 <= customer_wait_days <= 365:
        raise ProcedureError("Invalid customer wait duration")
    lease_id = uuid4()
    row = await db_pool.fetch_one(
        """UPDATE procedure_runs SET lease_id = %s, lease_until = now() + interval '10 minutes'
           WHERE tenant_id = %s AND id = %s
             AND status IN ('running', 'waiting_customer', 'waiting_approval')
             AND (lease_until IS NULL OR lease_until <= now())
           RETURNING *""", (lease_id, tenant_id, run_id),
    )
    if not row:
        raise ProcedureError("Run is unavailable or already being processed")
    try:
        version = await db_pool.fetch_one(
            """SELECT status, definition_json FROM procedure_versions WHERE tenant_id = %s AND id = %s""",
            (tenant_id, row["procedure_version_id"]),
        )
        if not version:
            raise ProcedureError("Pinned version not found")
        count = await db_pool.fetch_one(
            "SELECT count(*) AS n FROM procedure_run_steps WHERE tenant_id = %s AND run_id = %s",
            (tenant_id, run_id),
        )
        stopped = version["status"] == "stopped"
        expired = (row["status"] == "waiting_customer" and row["deadline_at"] is not None
                   and row["deadline_at"] <= datetime.now(timezone.utc))
        if stopped or expired:
            status = "handed_off" if stopped else "expired"
            reason = "procedure_version_stopped" if stopped else "customer_response_expired"
            result = None
        else:
            if row["status"] == "waiting_approval":
                raise ProcedureError("Action outcome requires the verified action store")
            state = RunState(version_id=str(row["procedure_version_id"]), current_step_id=row["current_step_id"],
                             variables=row["vars_json"], attempts=row["attempts_json"],
                             status=row["status"], executed_steps=count["n"])
            result = await execute_step(Procedure.model_validate(version["definition_json"]), state,
                                        read=read, answer_kind=answer_kind, answer_value=answer_value)
            if result.trace["outcome"] == "proposal_required":
                raise ProcedureError("Action proposal store must be connected before advancing")
            status, reason = result.state.status, None

        async with db_pool.get_db_connection() as conn:
            async with conn.transaction():
                async with conn.cursor() as cur:
                    await cur.execute(
                        """SELECT r.id, v.status AS version_status FROM procedure_runs r
                           JOIN procedure_versions v ON v.tenant_id = r.tenant_id AND v.id = r.procedure_version_id
                           WHERE r.tenant_id = %s AND r.id = %s AND r.lease_id = %s AND r.lease_until > now()
                           FOR UPDATE OF r, v""", (tenant_id, run_id, lease_id),
                    )
                    locked = await cur.fetchone()
                    if not locked:
                        raise ProcedureError("Procedure run lease expired or was replaced")
                    if locked["version_status"] == "stopped" and not stopped:
                        raise ProcedureError("Procedure version stopped while processing")
                    if result is None:
                        if count["n"] < 50:
                            await cur.execute(
                                """INSERT INTO procedure_run_steps
                                   (tenant_id, run_id, seq, step_id, step_type, started_at, ended_at,
                                    outcome, error, is_test_run)
                                   VALUES (%s, %s, %s, %s, 'system', now(), now(), %s, %s, %s)""",
                                (tenant_id, run_id, count["n"] + 1, row["current_step_id"], status, reason, is_test_run),
                            )
                        await cur.execute(
                            """UPDATE procedure_runs SET status = %s, lease_id = NULL, lease_until = NULL,
                                      updated_at = now() WHERE tenant_id = %s AND id = %s AND lease_id = %s""",
                            (status, tenant_id, run_id, lease_id),
                        )
                        return {"status": status, "reason": reason}
                    trace = result.trace
                    await cur.execute(
                        """INSERT INTO procedure_run_steps
                           (tenant_id, run_id, seq, step_id, step_type, started_at, ended_at,
                            outcome, branch_taken, error, is_test_run)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                        (tenant_id, run_id, trace["seq"], trace["step_id"], trace["step_type"],
                         trace["started_at"], trace["ended_at"], trace["outcome"], trace["branch_taken"],
                         trace["error"], is_test_run),
                    )
                    deadline = (row["deadline_at"] or datetime.now(timezone.utc) + timedelta(days=customer_wait_days)
                                if status == "waiting_customer" else None)
                    await cur.execute(
                        """UPDATE procedure_runs SET status = %s, current_step_id = %s,
                           vars_json = %s, attempts_json = %s, deadline_at = %s,
                           lease_id = NULL, lease_until = NULL, updated_at = now()
                           WHERE tenant_id = %s AND id = %s AND lease_id = %s""",
                        (status, result.state.current_step_id, Jsonb(result.state.variables),
                         Jsonb(result.state.attempts), deadline, tenant_id, run_id, lease_id),
                    )
                    return {"status": status, "trace": trace, "output": result.output}
    finally:
        await db_pool.execute(
            """UPDATE procedure_runs SET lease_id = NULL, lease_until = NULL
               WHERE tenant_id = %s AND id = %s AND lease_id = %s""", (tenant_id, run_id, lease_id),
        )
