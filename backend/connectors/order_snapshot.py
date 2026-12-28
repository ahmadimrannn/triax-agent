"""Read ticket-bound order data only for the currently active turn."""
from connectors.orders import Order
from tools import db_pool


async def load_order_snapshot(state):
    tenant_id, ticket_id = state.get("tenant_id"), state.get("ticket_id")
    if not tenant_id or not ticket_id:
        return []
    row = await db_pool.fetch_one("""SELECT t.order_snapshot FROM tickets t
        LEFT JOIN conversation_turns v ON v.id = t.active_turn_id AND v.ticket_id = t.id
        WHERE t.tenant_id = %s AND t.id = %s AND ((%s::uuid IS NULL AND t.active_turn_id IS NULL)
          OR (t.active_turn_id = %s AND v.revision = %s))""",
        (tenant_id, ticket_id, state.get("turn_id"), state.get("turn_id"), state.get("turn_revision")))
    return [Order.model_validate(item) for item in (row.get("order_snapshot") or [])] if row else []
