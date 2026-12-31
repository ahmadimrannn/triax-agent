"""Drive a pinned procedure until it waits or completes."""

from typing import Any

from procedures.connector_reads import read_operation
from procedures.executor import ProcedureError
from procedures.storage import advance_run


async def drive_run(state: dict, run_id: Any, *, answer_kind: str | None = None,
                    answer_value: Any = None, is_test_run: bool = False) -> dict:
    """Return the latest output and trace without sending a customer message."""
    tenant_id = state.get("tenant_id")
    if not tenant_id:
        raise ProcedureError("Tenant is required")

    async def read(connector: str, operation: str, inputs: dict):
        return await read_operation(state, connector, operation, inputs)

    trace = []
    for _ in range(50):
        result = await advance_run(tenant_id, run_id, read=read, answer_kind=answer_kind,
                                   answer_value=answer_value, is_test_run=is_test_run,
                                   customer_wait_days=(state.get("tenant_config") or {}).get("procedure_wait_days", 3))
        answer_kind = answer_value = None
        if result.get("trace"):
            trace.append(result["trace"])
        if result["status"] != "running":
            return {**result, "trace": trace}
    raise ProcedureError("Procedure execution limit reached")
