import logging
from uuid import UUID

from tools.db_pool import execute, fetch_all, fetch_one
from utils.resilience import with_resilience

logger = logging.getLogger(__name__)


@with_resilience()
async def set_ticket_thread_id(ticket_id: UUID, thread_id: str) -> None:
    """Persist the LangGraph checkpoint thread_id on the tickets row."""
    await execute(
        """
        UPDATE tickets
        SET thread_id = %s
        WHERE id = %s
        """,
        (thread_id, ticket_id),
    )


@with_resilience()
async def get_ticket_thread_id(ticket_id: UUID) -> str | None:
    """Fetch the LangGraph checkpoint thread_id for a ticket."""
    row = await fetch_one(
        """
        SELECT thread_id
        FROM tickets
        WHERE id = %s
        """,
        (ticket_id,),
    )
    return row["thread_id"] if row else None


@with_resilience()
async def claim_proposal_decision(
    ticket_id: UUID,
    new_status: str,
    decided_by: str,
    note: str | None = None,
) -> bool:
    """
    Single-use atomic guard: transitions proposals for ticket_id from 'drafted'
    to new_status ('approved' or 'rejected'). Returns True iff at least one
    row was transitioned (so concurrent/repeat clicks return False).
    """
    rows = await fetch_all(
        """
        UPDATE proposals
        SET status = %s,
            decided_by = %s,
            decided_at = now(),
            decision_note = %s,
            updated_at = now()
        WHERE ticket_id = %s
          AND status = 'drafted'
        RETURNING proposal_id
        """,
        (new_status, decided_by, note, ticket_id),
    )
    return len(rows) > 0
