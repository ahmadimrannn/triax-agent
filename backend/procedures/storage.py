"""Tenant-scoped advancement of pinned procedure runs."""

from datetime import datetime, timedelta, timezone
from dataclasses import replace
from typing import Any
from uuid import uuid4

from psycopg.types.json import Jsonb

from procedures.executor import ProcedureError, ReadOperation, RunState, execute_step
from procedures.models import Act, Procedure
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
                           (tenant_id, ticket_id, issue_id, procedure_version_id, status, current_step_id, thread_id, origin_thread_id)
                       SELECT %s, t.id, %s, v.id, 'running', v.definition_json->>'start_step_id', %s, %s
                       FROM tickets t JOIN procedure_versions v ON v.tenant_id = t.tenant_id
                       WHERE t.tenant_id = %s AND t.id = %s AND v.id = %s
                         AND v.status = 'published' AND coalesce(v.definition_json->>'start_step_id', '') <> ''
                       ON CONFLICT (tenant_id, ticket_id, thread_id, issue_id) DO NOTHING
                       RETURNING id, procedure_version_id, status""",
                    (tenant_id, issue_id, thread_id, thread_id, tenant_id, ticket_id, version_id),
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


async def handoff_waiting_run(tenant_id: Any, run_id: Any, ticket_context: dict, reason: str) -> None:
    """Close an undeliverable question as an operator handoff, atomically."""
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """SELECT r.ticket_id, r.current_step_id FROM procedure_runs r
                       JOIN tickets t ON t.tenant_id = r.tenant_id AND t.id = r.ticket_id
                       WHERE r.tenant_id = %s AND r.id = %s AND r.ticket_id = %s
                         AND r.thread_id = %s AND r.status = 'waiting_customer'
                         AND (r.lease_until IS NULL OR r.lease_until <= now())
                         AND t.active_turn_id IS NOT DISTINCT FROM %s::uuid
                       FOR UPDATE OF r, t""",
                    (tenant_id, run_id, ticket_context["ticket_id"], ticket_context["thread_id"],
                     ticket_context.get("turn_id")),
                )
                row = await cur.fetchone()
                if not row:
                    raise ProcedureError("Customer wait is no longer available")
                await cur.execute(
                    """INSERT INTO procedure_run_steps
                       (tenant_id, run_id, seq, step_id, step_type, started_at, ended_at, outcome, error)
                       SELECT %s, %s, count(*) + 1, %s, 'system', now(), now(), 'handed_off', %s
                       FROM procedure_run_steps WHERE tenant_id = %s AND run_id = %s
                       HAVING count(*) < 50""",
                    (tenant_id, run_id, row["current_step_id"], reason, tenant_id, run_id),
                )
                await _create_handoff(cur, tenant_id, run_id, row["ticket_id"],
                                      ticket_context.get("turn_id"), reason, "")
                await cur.execute(
                    """UPDATE procedure_runs SET status = 'handed_off', deadline_at = NULL,
                       last_output_json = %s, updated_at = now() WHERE tenant_id = %s AND id = %s""",
                    (Jsonb({"reason_code": reason}), tenant_id, run_id),
                )


async def queue_question(tenant_id: Any, run_id: Any, ticket_context: dict) -> None:
    """Hold a second question until the first question has been answered."""
    row = await db_pool.fetch_one(
        """UPDATE procedure_runs SET question_queued = TRUE, deadline_at = NULL, updated_at = now()
           WHERE tenant_id = %s AND id = %s AND ticket_id = %s AND thread_id = %s
             AND status = 'waiting_customer' AND (lease_until IS NULL OR lease_until <= now())
           RETURNING id""",
        (tenant_id, run_id, ticket_context["ticket_id"], ticket_context["thread_id"]),
    )
    if not row:
        raise ProcedureError("Question could not be queued")


async def next_queued_question(state: dict, completed_run_id: Any) -> dict | None:
    """Attach the next question to this turn, recording the choice for retries."""
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """SELECT r.origin_thread_id, r.next_question_run_id FROM procedure_runs r
                       JOIN tickets t ON t.tenant_id = r.tenant_id AND t.id = r.ticket_id
                       JOIN conversation_turns v ON v.id = t.active_turn_id AND v.ticket_id = t.id
                       WHERE r.tenant_id = %s AND r.id = %s AND r.ticket_id = %s
                         AND r.thread_id = %s AND r.status IN ('done', 'handed_off', 'expired')
                         AND t.customer_id = %s AND t.identity_level = 'verified'
                         AND v.id = %s AND v.revision = %s AND v.status IN ('open', 'needs_human_reply')
                       FOR UPDATE OF r, t, v""",
                    (state["tenant_id"], completed_run_id, state["ticket_id"], state["thread_id"],
                     state["customer_id"], state["turn_id"], state["turn_revision"]),
                )
                parent = await cur.fetchone()
                if not parent:
                    return None
                if parent["next_question_run_id"]:
                    await cur.execute(
                        """SELECT id, last_output_json FROM procedure_runs WHERE tenant_id = %s
                           AND id = %s AND ticket_id = %s AND thread_id = %s AND status = 'waiting_customer'""",
                        (state["tenant_id"], parent["next_question_run_id"], state["ticket_id"], state["thread_id"]),
                    )
                    return await cur.fetchone()
                await cur.execute(
                    """SELECT id FROM procedure_runs WHERE tenant_id = %s AND ticket_id = %s
                         AND origin_thread_id = %s AND question_queued AND status = 'waiting_customer'
                         AND (lease_until IS NULL OR lease_until <= now())
                       ORDER BY started_at, id LIMIT 1 FOR UPDATE SKIP LOCKED""",
                    (state["tenant_id"], state["ticket_id"], parent["origin_thread_id"]),
                )
                candidate = await cur.fetchone()
                if not candidate:
                    return None
                days = (state.get("tenant_config") or {}).get("procedure_wait_days", 3)
                if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 365:
                    raise ProcedureError("Invalid customer wait duration")
                await cur.execute(
                    """UPDATE procedure_runs SET thread_id = %s, question_queued = FALSE,
                       deadline_at = now() + (%s * interval '1 day'), updated_at = now()
                       WHERE tenant_id = %s AND id = %s RETURNING id, last_output_json""",
                    (state["thread_id"], days, state["tenant_id"], candidate["id"]),
                )
                selected = await cur.fetchone()
                await cur.execute("UPDATE procedure_runs SET next_question_run_id = %s WHERE tenant_id = %s AND id = %s",
                                  (candidate["id"], state["tenant_id"], completed_run_id))
                return selected


async def expire_customer_waits(limit: int = 100) -> int:
    """Expire delivered questions without disturbing a newer active turn."""
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """SELECT r.tenant_id, r.id, r.ticket_id, r.current_step_id, r.origin_thread_id, v.id AS turn_id
                       FROM procedure_runs r JOIN tickets t ON t.tenant_id = r.tenant_id AND t.id = r.ticket_id
                       JOIN conversation_turns v ON v.id = t.active_turn_id AND v.ticket_id = t.id
                       WHERE r.status = 'waiting_customer' AND NOT r.question_queued
                         AND r.deadline_at <= now() AND (r.lease_until IS NULL OR r.lease_until <= now())
                         AND v.status = 'waiting_on_customer'
                         AND v.required_field = 'procedure:' || r.id::text || ':' || t.customer_id::text
                       ORDER BY r.deadline_at LIMIT %s FOR UPDATE OF r, t, v SKIP LOCKED""", (limit,),
                )
                rows = await cur.fetchall()
                for row in rows:
                    await cur.execute(
                        """INSERT INTO procedure_run_steps
                           (tenant_id, run_id, seq, step_id, step_type, started_at, ended_at, outcome, error)
                           SELECT %s, %s, count(*) + 1, %s, 'system', now(), now(), 'expired', 'customer_response_expired'
                           FROM procedure_run_steps WHERE tenant_id = %s AND run_id = %s HAVING count(*) < 50""",
                        (row["tenant_id"], row["id"], row["current_step_id"], row["tenant_id"], row["id"]),
                    )
                    await _create_handoff(cur, row["tenant_id"], row["id"], row["ticket_id"], row["turn_id"],
                                          "customer_response_expired", "")
                    await cur.execute(
                        """UPDATE procedure_runs SET status = 'expired', last_output_json = %s, updated_at = now()
                           WHERE tenant_id = %s AND id = %s""",
                        (Jsonb({"reason_code": "customer_response_expired"}), row["tenant_id"], row["id"]),
                    )
                    await cur.execute(
                        """SELECT id, current_step_id FROM procedure_runs WHERE tenant_id = %s AND ticket_id = %s
                           AND origin_thread_id = %s AND status = 'waiting_customer' AND question_queued
                           FOR UPDATE""", (row["tenant_id"], row["ticket_id"], row["origin_thread_id"]),
                    )
                    for queued in await cur.fetchall():
                        await cur.execute(
                            """INSERT INTO procedure_run_steps
                               (tenant_id, run_id, seq, step_id, step_type, started_at, ended_at, outcome, error)
                               SELECT %s, %s, count(*) + 1, %s, 'system', now(), now(), 'handed_off', 'prior_question_expired'
                               FROM procedure_run_steps WHERE tenant_id = %s AND run_id = %s HAVING count(*) < 50""",
                            (row["tenant_id"], queued["id"], queued["current_step_id"], row["tenant_id"], queued["id"]),
                        )
                        await _create_handoff(cur, row["tenant_id"], queued["id"], row["ticket_id"], row["turn_id"],
                                              "prior_question_expired", "")
                        await cur.execute(
                            """UPDATE procedure_runs SET status = 'handed_off', question_queued = FALSE,
                               last_output_json = %s, updated_at = now() WHERE tenant_id = %s AND id = %s""",
                            (Jsonb({"reason_code": "prior_question_expired"}), row["tenant_id"], queued["id"]),
                        )
                return len(rows)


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
        if stopped or expired or count["n"] >= 50:
            status = "expired" if expired and not stopped else "handed_off"
            reason = ("procedure_version_stopped" if stopped else
                      "customer_response_expired" if expired else "procedure_step_limit")
            result = None
        else:
            action_snapshot = None
            if row["status"] == "waiting_approval":
                action_snapshot = await db_pool.fetch_one("""SELECT id, status FROM action_proposals
                    WHERE tenant_id = %s AND run_id = %s AND step_id = %s""",
                    (tenant_id, run_id, row["current_step_id"]))
                outcomes = {"succeeded": "succeeded", "rejected": "rejected", "expired": "rejected",
                            "failed": "blocked", "blocked_by_kill_switch": "blocked", "needs_check": "needs_check"}
                if not action_snapshot or action_snapshot["status"] not in outcomes:
                    raise ProcedureError("Action outcome is not ready")
            state = RunState(version_id=str(row["procedure_version_id"]), current_step_id=row["current_step_id"],
                             variables=row["vars_json"], attempts=row["attempts_json"],
                             status=row["status"], executed_steps=count["n"])
            definition = Procedure.model_validate(version["definition_json"])
            result = await execute_step(definition, state,
                                        read=read, answer_kind=answer_kind, answer_value=answer_value,
                                        action_result=outcomes[action_snapshot["status"]] if action_snapshot else None)
            prepared = None
            if result.trace["outcome"] == "proposal_required":
                from actions.proposals import prepare_action
                step = next(item for item in definition.steps if item.id == state.current_step_id)
                if not isinstance(step, Act):
                    raise ProcedureError("Action step is unavailable")
                try:
                    if is_test_run:
                        raise ValueError("Persisted test runs cannot create proposals")
                    prepared = await prepare_action(ticket_context, result.output["action_type"], result.output["params"])
                except Exception:
                    result.state.status, result.state.current_step_id = "running", step.on_blocked
                    result = replace(result, trace={**result.trace, "outcome": "blocked", "error": "action_preflight_failed"},
                                     output={})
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
                    if result is not None and action_snapshot is not None:
                        await cur.execute("SELECT status FROM action_proposals WHERE tenant_id = %s AND id = %s FOR SHARE",
                                          (tenant_id, action_snapshot["id"]))
                        action_now = await cur.fetchone()
                        if not action_now or action_now["status"] != action_snapshot["status"]:
                            raise ProcedureError("Action outcome changed during continuation")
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
                    if result is not None and prepared is not None:
                        from actions.proposals import insert_proposal
                        try:
                            proposal_id = await insert_proposal(cur, ticket_context, run_id, state.current_step_id, prepared)
                            result = replace(result, output={"proposal_id": str(proposal_id)})
                        except ValueError:
                            result.state.status, result.state.current_step_id = "running", step.on_blocked
                            result = replace(result, trace={**result.trace, "outcome": "blocked", "error": "action_policy_blocked"},
                                             output={})
                        status = result.state.status
                    if result is None:
                        if count["n"] < 50:
                            await cur.execute(
                                """INSERT INTO procedure_run_steps
                                   (tenant_id, run_id, seq, step_id, step_type, started_at, ended_at,
                                    outcome, error, is_test_run)
                                   VALUES (%s, %s, %s, %s, 'system', now(), now(), %s, %s, %s)""",
                                (tenant_id, run_id, count["n"] + 1, row["current_step_id"], status, reason, is_test_run),
                            )
                        if not is_test_run:
                            await _create_handoff(cur, tenant_id, run_id, row["ticket_id"],
                                                  ticket_context.get("turn_id"), reason, "")
                        await cur.execute(
                            """UPDATE procedure_runs SET status = %s, last_output_json = %s,
                                      lease_id = NULL, lease_until = NULL, updated_at = now()
                               WHERE tenant_id = %s AND id = %s AND lease_id = %s""",
                            (status, Jsonb({"reason_code": reason}), tenant_id, run_id, lease_id),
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
                           vars_json = %s, attempts_json = %s, deadline_at = %s, last_output_json = %s,
                           last_answer_turn_id = CASE WHEN %s THEN %s ELSE last_answer_turn_id END,
                           last_answer_revision = CASE WHEN %s THEN %s ELSE last_answer_revision END,
                           lease_id = NULL, lease_until = NULL, updated_at = now()
                           WHERE tenant_id = %s AND id = %s AND lease_id = %s""",
                        (status, result.state.current_step_id, Jsonb(result.state.variables),
                         Jsonb(result.state.attempts), deadline, Jsonb(result.output),
                         answer_kind is not None, ticket_context.get("turn_id"),
                         answer_kind is not None, ticket_context.get("turn_revision"),
                         tenant_id, run_id, lease_id),
                    )
                    return {"status": status, "trace": trace, "output": result.output}
    finally:
        await db_pool.execute(
            """UPDATE procedure_runs SET lease_id = NULL, lease_until = NULL
               WHERE tenant_id = %s AND id = %s AND lease_id = %s""", (tenant_id, run_id, lease_id),
        )
