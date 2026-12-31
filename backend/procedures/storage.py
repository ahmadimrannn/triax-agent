"""Tenant-scoped, serialized advancement of a pinned procedure run."""

from datetime import datetime, timedelta, timezone
from typing import Any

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
                      is_test_run: bool = False,
                      customer_wait_days: int = 3) -> dict:
    """Lock one run, advance once and save its trace in the same transaction.

    A provider write must never be performed by the supplied read callback.
    This function is not yet connected to an HTTP endpoint or a graph node.
    """
    if isinstance(customer_wait_days, bool) or not isinstance(customer_wait_days, int) or not 1 <= customer_wait_days <= 365:
        raise ProcedureError("Invalid customer wait duration")
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """SELECT r.id, r.procedure_version_id, r.current_step_id, r.vars_json,
                              r.attempts_json, r.status, r.deadline_at, v.status AS version_status,
                              v.definition_json,
                              (SELECT count(*) FROM procedure_run_steps s
                               WHERE s.tenant_id = r.tenant_id AND s.run_id = r.id) AS step_count
                       FROM procedure_runs r
                       JOIN procedure_versions v ON v.tenant_id = r.tenant_id
                                                AND v.id = r.procedure_version_id
                       WHERE r.tenant_id = %s AND r.id = %s FOR UPDATE OF r""",
                    (tenant_id, run_id),
                )
                row = await cur.fetchone()
                if not row:
                    raise ProcedureError("Procedure run not found")
                stop = row["version_status"] == "stopped"
                expired = (row["status"] == "waiting_customer" and row["deadline_at"] is not None
                           and row["deadline_at"] <= datetime.now(timezone.utc))
                if stop or expired:
                    if row["status"] not in {"running", "waiting_customer", "waiting_approval"}:
                        raise ProcedureError("Run is not active")
                    status = "handed_off" if stop else "expired"
                    reason = "procedure_version_stopped" if stop else "customer_response_expired"
                    await cur.execute(
                        """UPDATE procedure_runs SET status = %s, updated_at = now()
                           WHERE tenant_id = %s AND id = %s
                             AND status IN ('running', 'waiting_customer', 'waiting_approval')""",
                        (status, tenant_id, run_id),
                    )
                    if row["step_count"] < 50:
                        await cur.execute(
                            """INSERT INTO procedure_run_steps
                               (tenant_id, run_id, seq, step_id, step_type, started_at, ended_at,
                                outcome, error, is_test_run)
                               VALUES (%s, %s, %s, %s, 'system', now(), now(), %s, %s, %s)""",
                            (tenant_id, run_id, row["step_count"] + 1, row["current_step_id"],
                             status, reason, is_test_run),
                        )
                    return {"status": status, "reason": reason}
                if row["status"] == "waiting_approval":
                    raise ProcedureError("Action outcome requires the verified action store")
                procedure = Procedure.model_validate(row["definition_json"])
                state = RunState(version_id=str(row["procedure_version_id"]),
                                 current_step_id=row["current_step_id"],
                                 variables=row["vars_json"], attempts=row["attempts_json"],
                                 status=row["status"], executed_steps=row["step_count"])
                result = await execute_step(procedure, state, read=read, answer_kind=answer_kind,
                                            answer_value=answer_value)
                if result.trace["outcome"] == "proposal_required":
                    raise ProcedureError("Action proposal store must be connected before advancing")
                trace = result.trace
                deadline = None
                if result.state.status == "waiting_customer":
                    deadline = row["deadline_at"] or datetime.now(timezone.utc) + timedelta(days=customer_wait_days)
                await cur.execute(
                    """INSERT INTO procedure_run_steps
                           (tenant_id, run_id, seq, step_id, step_type, started_at, ended_at,
                            outcome, branch_taken, error, is_test_run)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (tenant_id, run_id, trace["seq"], trace["step_id"], trace["step_type"],
                     trace["started_at"], trace["ended_at"], trace["outcome"], trace["branch_taken"],
                     trace["error"], is_test_run),
                )
                await cur.execute(
                    """UPDATE procedure_runs SET status = %s, current_step_id = %s,
                           vars_json = %s, attempts_json = %s, deadline_at = %s, updated_at = now()
                       WHERE tenant_id = %s AND id = %s""",
                    (result.state.status, result.state.current_step_id, Jsonb(result.state.variables),
                     Jsonb(result.state.attempts), deadline, tenant_id, run_id),
                )
                return {"status": result.state.status, "trace": trace, "output": result.output}
