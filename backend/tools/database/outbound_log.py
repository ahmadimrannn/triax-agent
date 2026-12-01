import logging
from uuid import UUID

from tools.db_pool import fetch_all, insert_and_return_id
from utils.resilience import with_resilience

logger = logging.getLogger(__name__)


@with_resilience()
async def log_outbound_send(ticket_id: UUID, source: str, message_id: str) -> UUID | None:
    """Record one outbound customer-facing send in outbound_log."""
    return await insert_and_return_id(
        """
        INSERT INTO outbound_log (ticket_id, source, message_id)
        VALUES (%s, %s, %s)
        RETURNING id
        """,
        (ticket_id, source, message_id),
    )


@with_resilience()
async def get_outbound_logs(ticket_id: UUID) -> list[dict]:
    """Return all outbound_log rows for a ticket."""
    return await fetch_all(
        """
        SELECT id, ticket_id, source, message_id, sent_at
        FROM outbound_log
        WHERE ticket_id = %s
        ORDER BY sent_at ASC
        """,
        (ticket_id,),
    )
