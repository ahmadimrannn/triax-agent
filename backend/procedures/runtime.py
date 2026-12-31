"""Drive a pinned procedure until it waits or completes."""

from typing import Any
from uuid import UUID

from procedures.connector_reads import read_operation
from procedures.executor import ProcedureError
from procedures.storage import advance_run
from tools import db_pool


async def rebind_customer_wait(state: dict) -> dict | None:
    """Bind a delivered procedure question to the newly admitted graph turn.

    The marker comes from the previously sent turn, not from customer text.
    Admission has already checked the conversation owner and identity_node has
    verified this delivery. The transaction fences stale or concurrent turns.
    """
    marker = state.get("required_field")
    if (not state.get("conversation_delivery") or not state.get("pending_question")
            or not isinstance(marker, str) or not marker.startswith("procedure:")):
        return None
    try:
        _, run_part, customer_part = marker.split(":")
        run_id, customer_id = UUID(run_part), UUID(customer_part)
    except ValueError:
        return None
    if (state.get("identity_level") != "verified"
            or str(state.get("customer_id") or "") != str(customer_id)):
        raise ProcedureError("Verified customer identity is required to resume")
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    """SELECT t.id FROM tickets t JOIN conversation_turns v
                         ON v.id = t.active_turn_id AND v.ticket_id = t.id
                       WHERE t.tenant_id = %s AND t.id = %s AND v.id = %s
                         AND v.revision = %s AND v.status = 'open'
                         AND t.customer_id = %s AND t.identity_level = 'verified'
                         AND t.identity_source = %s AND v.required_field = %s
                         AND v.pending_question = %s FOR UPDATE OF t, v""",
                    (state["tenant_id"], state["ticket_id"], state["turn_id"],
                     state["turn_revision"], state["customer_id"], state.get("identity_source"),
                     marker, state["pending_question"]),
                )
                if not await cur.fetchone():
                    raise ProcedureError("Customer turn is no longer current")
                await cur.execute(
                    """UPDATE procedure_runs SET thread_id = %s, updated_at = now()
                       WHERE tenant_id = %s AND ticket_id = %s AND id = %s
                         AND (status = 'waiting_customer' OR
                              (thread_id = %s AND status IN ('running', 'done', 'handed_off', 'expired', 'failed')))
                         AND (lease_until IS NULL OR lease_until <= now())
                       RETURNING id, issue_id, procedure_version_id""",
                    (state["thread_id"], state["tenant_id"], state["ticket_id"], run_id, state["thread_id"]),
                )
                row = await cur.fetchone()
                if not row:
                    raise ProcedureError("Customer wait is unavailable")
                return row


async def drive_run(state: dict, run_id: Any, *, answer_kind: str | None = None,
                    answer_value: Any = None, is_test_run: bool = False) -> dict:
    """Return the latest output and trace without sending a customer message."""
    tenant_id = state.get("tenant_id")
    if not tenant_id or not state.get("ticket_id") or not state.get("thread_id"):
        raise ProcedureError("Tenant, ticket and thread are required")
    run = await db_pool.fetch_one(
        """SELECT id, status, last_output_json, origin_thread_id, last_answer_turn_id, last_answer_revision FROM procedure_runs
           WHERE tenant_id = %s AND id = %s AND ticket_id = %s AND thread_id = %s""",
        (tenant_id, run_id, state["ticket_id"], state["thread_id"]),
    )
    if not run:
        raise ProcedureError("Procedure run does not belong to this ticket and thread")
    if (answer_kind is not None and state.get("turn_id")
            and str(run["last_answer_turn_id"] or "") == str(state["turn_id"])
            and run["last_answer_revision"] == state.get("turn_revision")):
        answer_kind = answer_value = None
    if run["status"] in {"done", "handed_off", "expired", "failed"}:
        return {"status": run["status"], "output": run["last_output_json"], "trace": []}
    if run["status"] == "waiting_customer" and answer_kind is None:
        return {"status": "waiting_customer", "output": run["last_output_json"], "trace": []}

    async def read(connector: str, operation: str, inputs: dict):
        return await read_operation({**state, "procedure_origin_thread_id": run["origin_thread_id"]},
                                    connector, operation, inputs)

    trace = []
    for _ in range(50):
        result = await advance_run(tenant_id, run_id, read=read, ticket_context=state, answer_kind=answer_kind,
                                   answer_value=answer_value, is_test_run=is_test_run,
                                   customer_wait_days=(state.get("tenant_config") or {}).get("procedure_wait_days", 3))
        answer_kind = answer_value = None
        if result.get("trace"):
            trace.append(result["trace"])
        if result["status"] != "running":
            return {**result, "trace": trace}
    raise ProcedureError("Procedure execution limit reached")
