"""Tenant-scoped advancement of pinned procedure runs."""

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from psycopg.types.json import Jsonb

from procedures.executor import ProcedureError, ReadOperation, RunState, execute_step
from procedures.models import Procedure
from tools import db_pool


async def _create_handoff(cur, tenant_id, run_id, ticket_id, turn_id, reason, note):
    await cur.execute(
        """INSERT INTO procedure_handoffs (tenant_id, run_id, reason_code, note, trace_json)
           SELECT %s, %s, %s, %s,
                  coalesce(jsonb_agg(to_jsonb(s) ORDER BY s.seq), '[]'::jsonb)
           FROM procedure_run_steps s WHERE s.tenant_id = %s AND s.run_id = %s
           ON CONFLICT (tenant_id, run_id) DO NOTHING""",
        (tenant_id, run_id, reason, note, tenant_id, run_id),
    )
    await cur.execute("UPDATE tickets SET status = 'needs_human_reply' WHERE tenant_id = %s AND id = %s",
                      (tenant_id, ticket_id))
    if turn_id:
        await cur.execute(
            """UPDATE conversation_turns SET status = 'needs_human_reply', processing_lease_until = NULL
               WHERE id = %s AND ticket_id = %s AND status IN ('open', 'draft_pending', 'waiting_on_customer')""",
            (turn_id, ticket_id),
        )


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
                      ticket_context: dict,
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
        if (str(row["ticket_id"]) != str(ticket_context.get("ticket_id"))
                or row["thread_id"] != ticket_context.get("thread_id")):
            raise ProcedureError("Procedure run does not match ticket context")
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
                    await cur.execute(
                        """SELECT t.customer_id, t.identity_level, t.identity_source,
                                  t.active_turn_id, v.revision AS active_revision
                           FROM tickets t LEFT JOIN conversation_turns v
                             ON v.id = t.active_turn_id AND v.ticket_id = t.id
                           WHERE t.tenant_id = %s AND t.id = %s FOR SHARE OF t""",
                        (tenant_id, row["ticket_id"]),
                    )
                    ticket = await cur.fetchone()
                    if ticket and ticket["active_turn_id"]:
                        await cur.execute(
                            """SELECT revision, status FROM conversation_turns
                               WHERE id = %s AND ticket_id = %s FOR SHARE""",
                            (ticket["active_turn_id"], row["ticket_id"]),
                        )
                        turn = await cur.fetchone()
                        if not turn or turn["revision"] != ticket_context.get("turn_revision"):
                            raise ProcedureError("Ticket turn changed during procedure step")
                        if turn["status"] not in {"open", "draft_pending", "needs_human_reply", "waiting_on_customer"}:
                            raise ProcedureError("Ticket turn cannot accept procedure results")
                    if (not ticket or str(ticket["customer_id"] or "") != str(ticket_context.get("customer_id") or "")
                            or ticket["identity_level"] != ticket_context.get("identity_level")
                            or ticket["identity_source"] != ticket_context.get("identity_source")
                            or str(ticket["active_turn_id"] or "") != str(ticket_context.get("turn_id") or "")
                            or (ticket["active_turn_id"] and ticket["active_revision"] != ticket_context.get("turn_revision"))):
                        raise ProcedureError("Ticket identity or active turn changed during procedure step")
                    if result is None:
                        if count["n"] < 50:
                            await cur.execute(
                                """INSERT INTO procedure_run_steps
                                   (tenant_id, run_id, seq, step_id, step_type, started_at, ended_at,
                                    outcome, error, is_test_run)
                                   VALUES (%s, %s, %s, %s, 'system', now(), now(), %s, %s, %s)""",
                                (tenant_id, run_id, count["n"] + 1, row["current_step_id"], status, reason, is_test_run),
                            )
                        if stopped and not is_test_run:
                            await _create_handoff(cur, tenant_id, run_id, row["ticket_id"],
                                                  ticket_context.get("turn_id"), reason, "")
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
                            outcome, branch_taken, error, is_test_run, inputs_summary, outputs_summary)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                        (tenant_id, run_id, trace["seq"], trace["step_id"], trace["step_type"],
                         trace["started_at"], trace["ended_at"], trace["outcome"], trace["branch_taken"],
                         trace["error"], is_test_run, Jsonb(trace["inputs_summary"]),
                         Jsonb(trace["outputs_summary"])),
                    )
                    if status == "handed_off" and not is_test_run:
                        await _create_handoff(cur, tenant_id, run_id, row["ticket_id"], ticket_context.get("turn_id"),
                                              result.output.get("reason_code", "procedure_handoff"),
                                              result.output.get("note", ""))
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
