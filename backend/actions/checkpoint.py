"""Resume only the action interrupt belonging to the same tenant and run."""

from langgraph.types import Command
from tools import db_pool


async def action_wait_ready(graph, tenant_id, action_id):
    row = await db_pool.fetch_one("""SELECT a.run_id, a.ticket_id, r.thread_id FROM action_proposals a
        JOIN procedure_runs r ON r.tenant_id = a.tenant_id AND r.id = a.run_id
        WHERE a.tenant_id = %s AND a.id = %s AND r.status = 'waiting_approval'
          AND r.current_step_id = a.step_id""", (tenant_id, action_id))
    if not row:
        return None
    config = {"configurable": {"thread_id": row["thread_id"]}, "callbacks": []}
    snapshot = await graph.aget_state(config)
    values = snapshot.values or {}
    waiting = (values.get("procedure_results") or {}).values()
    if ("action_wait" not in snapshot.next or str(values.get("tenant_id")) != str(tenant_id)
            or str(values.get("ticket_id")) != str(row["ticket_id"])
            or not any(str(item.get("run_id")) == str(row["run_id"]) and item.get("status") == "waiting_approval"
                       for item in waiting)):
        return None
    return config


async def resume_action(graph, tenant_id, action_id):
    action = await db_pool.fetch_one("""SELECT r.thread_id FROM action_proposals a JOIN procedure_runs r
        ON r.tenant_id = a.tenant_id AND r.id = a.run_id WHERE a.tenant_id = %s AND a.id = %s""", (tenant_id, action_id))
    if not action:
        return False
    lock_name = f"action-resume:{tenant_id}:{action['thread_id']}"
    async with db_pool.get_db_connection() as conn:
        cursor = await conn.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS acquired", (lock_name,))
        if not (await cursor.fetchone())["acquired"]:
            return False
        try:
            config = await action_wait_ready(graph, tenant_id, action_id)
            if config is None:
                return False
            try:
                async for _ in graph.astream(Command(resume={"action_id": str(action_id)}), config, stream_mode="values"):
                    pass
            except ValueError:
                from actions.execution import handoff_action
                await handoff_action(tenant_id, action_id, "action_followup_superseded")
            return True
        finally:
            await conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (lock_name,))
