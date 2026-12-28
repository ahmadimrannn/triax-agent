"""Durable note claims; ambiguous provider outcomes require operator recovery."""
from uuid import UUID
from tools import db_pool


async def claim_writeback(tenant_id, ticket_id, connector_id) -> UUID | None:
    row = await db_pool.fetch_one(
        """INSERT INTO crm_writebacks (tenant_id, ticket_id, connector_id)
           SELECT %s, t.id, c.id FROM tickets t JOIN connector_configs c ON c.tenant_id = t.tenant_id
           WHERE t.tenant_id = %s AND t.id = %s AND c.id = %s
           ON CONFLICT (ticket_id, connector_id) DO UPDATE SET status = 'claimed', claim_token = gen_random_uuid(), updated_at = now()
           WHERE crm_writebacks.tenant_id = EXCLUDED.tenant_id AND crm_writebacks.status = 'retryable'
           RETURNING claim_token""",
        (tenant_id, tenant_id, ticket_id, connector_id),
    )
    return row["claim_token"] if row else None


async def finish_writeback(tenant_id, ticket_id, connector_id, claim_token, *, note_id: str | None = None) -> None:
    """An unknown outcome stays visible and is never automatically repeated."""
    await db_pool.execute(
        """UPDATE crm_writebacks SET status = %s, note_id = %s, updated_at = now()
           WHERE tenant_id = %s AND ticket_id = %s AND connector_id = %s AND status = 'claimed' AND claim_token = %s""",
        ("sent" if note_id else "uncertain", note_id, tenant_id, ticket_id, connector_id, claim_token),
    )


async def mark_retryable(tenant_id, ticket_id, connector_id, claim_token):
    await db_pool.execute("""UPDATE crm_writebacks SET status = 'retryable', updated_at = now()
        WHERE tenant_id = %s AND ticket_id = %s AND connector_id = %s AND status = 'claimed' AND claim_token = %s""",
        (tenant_id, ticket_id, connector_id, claim_token))
