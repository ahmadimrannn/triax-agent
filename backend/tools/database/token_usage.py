from uuid import UUID

from tools.db_pool import execute, fetch_all
from utils.resilience import with_resilience


@with_resilience()
async def log_token_usage(
    ticket_id: UUID,
    tenant_id: UUID,
    node_name: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    total_tokens: int,
) -> None:
    """Record LLM token usage for a ticket node, tagged with tenant_id."""
    await execute(
        """
        INSERT INTO token_usage_log (
            ticket_id, tenant_id, node_name, model,
            input_tokens, output_tokens, total_tokens
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (ticket_id, tenant_id, node_name, model, input_tokens, output_tokens, total_tokens),
    )


@with_resilience()
async def get_ticket_token_usage(ticket_id: UUID) -> list[dict]:
    """Return all token_usage_log rows for a ticket."""
    return await fetch_all(
        """
        SELECT node_name, model, input_tokens, output_tokens, total_tokens, created_at
        FROM token_usage_log
        WHERE ticket_id = %s
        ORDER BY created_at ASC
        """,
        (ticket_id,),
    )
