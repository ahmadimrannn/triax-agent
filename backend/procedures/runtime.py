"""Drive a pinned procedure until it waits or completes."""

from typing import Any

from procedures.connector_reads import read_operation
from procedures.executor import ProcedureError
from procedures.storage import advance_run
from tools import db_pool


async def drive_run(state: dict, run_id: Any, *, answer_kind: str | None = None,
                    answer_value: Any = None, is_test_run: bool = False) -> dict:
    """Return the latest output and trace without sending a customer message."""
    tenant_id = state.get("tenant_id")
    if not tenant_id or not state.get("ticket_id") or not state.get("thread_id"):
        raise ProcedureError("Tenant, ticket and thread are required")
    run = await db_pool.fetch_one(
        """SELECT id FROM procedure_runs
           WHERE tenant_id = %s AND id = %s AND ticket_id = %s AND thread_id = %s""",
        (tenant_id, run_id, state["ticket_id"], state["thread_id"]),
    )
    if not run:
        raise ProcedureError("Procedure run does not belong to this ticket and thread")

    async def read(connector: str, operation: str, inputs: dict):
        return await read_operation(state, connector, operation, inputs)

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
