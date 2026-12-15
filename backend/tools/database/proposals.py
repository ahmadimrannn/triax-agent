import logging
from uuid import UUID

from tools.db_pool import execute, fetch_all, fetch_one
from utils.resilience import with_resilience

logger = logging.getLogger(__name__)


@with_resilience()
async def set_ticket_thread_id(ticket_id: UUID, tenant_id: UUID, thread_id: str) -> None:
    """Persist the LangGraph checkpoint thread_id on the tenant-scoped tickets row."""
    await execute(
        """
        UPDATE tickets
        SET thread_id = %s
        WHERE id = %s AND tenant_id = %s
        """,
        (thread_id, ticket_id, tenant_id),
    )


@with_resilience()
async def get_ticket_thread_id(ticket_id: UUID, tenant_id: UUID) -> str | None:
    """Fetch the LangGraph checkpoint thread_id for a tenant-scoped ticket."""
    row = await fetch_one(
        """
        SELECT thread_id
        FROM tickets
        WHERE id = %s AND tenant_id = %s
        """,
        (ticket_id, tenant_id),
    )
    return row["thread_id"] if row else None


@with_resilience()
async def mark_proposals_would_auto_send(
    ticket_id: UUID,
    tenant_id: UUID,
    would_auto_send: bool,
) -> None:
    """Record whether the gate would have auto-sent this ticket (used in Shadow/Assist reporting)."""
    await execute(
        """
        UPDATE proposals
        SET would_auto_send = %s,
            updated_at = now()
        WHERE ticket_id = %s AND tenant_id = %s
        """,
        (would_auto_send, ticket_id, tenant_id),
    )


@with_resilience()
async def label_proposal_shadow(
    proposal_id: UUID,
    tenant_id: UUID,
    verdict: str,
    note: str | None = None,
) -> bool:
    """Record human shadow-mode evaluation ('correct' or 'wrong') scoped by tenant_id."""
    rows = await fetch_all(
        """
        UPDATE proposals
        SET shadow_verdict = %s,
            shadow_note = %s,
            updated_at = now()
        WHERE proposal_id = %s AND tenant_id = %s
        RETURNING proposal_id
        """,
        (verdict, note, proposal_id, tenant_id),
    )
    return len(rows) > 0


@with_resilience()
async def claim_proposal_decision(
    ticket_id: UUID,
    tenant_id: UUID,
    new_status: str,
    decided_by: str,
    note: str | None = None,
    edited_text: str | None = None,
) -> bool:
    """
    Single-use atomic guard scoped by (ticket_id, tenant_id): transitions proposals
    from 'drafted' to new_status ('approved' or 'rejected'), optionally saving reviewer edits.
    """
    clean_edit = edited_text.strip() if isinstance(edited_text, str) and edited_text.strip() else None
    if clean_edit is not None:
        rows = await fetch_all(
            """
            UPDATE proposals
            SET status = %s,
                decided_by = %s,
                decided_at = now(),
                decision_note = %s,
                original_draft_text = CASE
                    WHEN draft_text IS DISTINCT FROM %s THEN COALESCE(original_draft_text, draft_text)
                    ELSE original_draft_text
                END,
                was_edited = CASE
                    WHEN draft_text IS DISTINCT FROM %s THEN TRUE
                    ELSE was_edited
                END,
                draft_text = %s,
                updated_at = now()
            WHERE ticket_id = %s
              AND tenant_id = %s
              AND status = 'drafted'
            RETURNING proposal_id
            """,
            (new_status, decided_by, note, clean_edit, clean_edit, clean_edit, ticket_id, tenant_id),
        )
        return len(rows) > 0

    rows = await fetch_all(
        """
        UPDATE proposals
        SET status = %s,
            decided_by = %s,
            decided_at = now(),
            decision_note = %s,
            updated_at = now()
        WHERE ticket_id = %s
          AND tenant_id = %s
          AND status = 'drafted'
        RETURNING proposal_id
        """,
        (new_status, decided_by, note, ticket_id, tenant_id),
    )
    return len(rows) > 0
