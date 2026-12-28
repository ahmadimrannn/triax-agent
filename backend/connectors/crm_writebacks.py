"""Durable note claims; ambiguous provider outcomes require operator recovery."""
from tools import db_pool


async def claim_writeback(tenant_id, ticket_id, connector_id) -> bool:
    row = await db_pool.fetch_one(
        """INSERT INTO crm_writebacks (tenant_id, ticket_id, connector_id)
           SELECT %s, t.id, c.id FROM tickets t JOIN connector_configs c ON c.tenant_id = t.tenant_id
           WHERE t.tenant_id = %s AND t.id = %s AND c.id = %s
           ON CONFLICT (ticket_id, connector_id) DO NOTHING RETURNING ticket_id""",
        (tenant_id, tenant_id, ticket_id, connector_id),
    )
    return bool(row)


async def finish_writeback(tenant_id, ticket_id, connector_id, *, note_id: str | None = None) -> None:
    """An unknown outcome stays visible and is never automatically repeated."""
    await db_pool.execute(
        """UPDATE crm_writebacks SET status = %s, note_id = %s, updated_at = now()
           WHERE tenant_id = %s AND ticket_id = %s AND connector_id = %s AND status = 'claimed'""",
        ("sent" if note_id else "uncertain", note_id, tenant_id, ticket_id, connector_id),
    )
