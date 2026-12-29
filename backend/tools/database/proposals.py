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
          AND (active_turn_id IS NULL OR active_turn_id = id)
        """,
        (ticket_id, tenant_id),
    )
    return row["thread_id"] if row else None


@with_resilience()
async def mark_proposals_would_auto_send(
    ticket_id: UUID,
    tenant_id: UUID,
    would_auto_send: bool,
    *,
    turn_id: UUID | None = None,
    turn_revision: int | None = None,
) -> None:
    """Record whether the gate would have auto-sent this ticket (used in Shadow/Assist reporting)."""
    await execute(
        """
        UPDATE proposals
        SET would_auto_send = %s,
            updated_at = now()
        WHERE ticket_id = %s AND tenant_id = %s
          AND turn_revision IS NOT DISTINCT FROM %s
          AND (%s::uuid IS NULL OR turn_id = %s::uuid)
        """,
        (would_auto_send, ticket_id, tenant_id, turn_revision, turn_id, turn_id),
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
            shadow_compared_at = NULL,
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
              AND turn_revision IS NULL
              AND EXISTS (SELECT 1 FROM active_ticket_proposals p WHERE p.proposal_id = proposals.proposal_id)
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
          AND turn_revision IS NULL
          AND EXISTS (SELECT 1 FROM active_ticket_proposals p WHERE p.proposal_id = proposals.proposal_id)
        RETURNING proposal_id
        """,
        (new_status, decided_by, note, ticket_id, tenant_id),
    )
    return len(rows) > 0


@with_resilience()
async def upsert_issue_decision(
    ticket_id: UUID,
    issue_id: str,
    tenant_id: UUID,
    decision: str,
    decided_by: str,
    edited_text: str | None = None,
    reject_reason: str | None = None,
) -> bool:
    """
    Record or update a per-issue decision before the ticket send is claimed.
    Returns False if the ticket send has already been claimed (locked).
    """
    claimed_row = await fetch_one(
        "SELECT ticket_id FROM ticket_send_claims WHERE ticket_id = %s AND tenant_id = %s",
        (ticket_id, tenant_id),
    )
    if claimed_row:
        return False

    clean_edit = edited_text.strip() if isinstance(edited_text, str) and edited_text.strip() else None
    clean_reason = reject_reason.strip() if isinstance(reject_reason, str) and reject_reason.strip() else None

    await execute(
        """
        INSERT INTO issue_decisions (
            ticket_id, issue_id, tenant_id, decision, edited_text, reject_reason, decided_by, decided_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, now())
        ON CONFLICT (ticket_id, issue_id) WHERE turn_revision IS NULL DO UPDATE SET
            decision = EXCLUDED.decision,
            edited_text = EXCLUDED.edited_text,
            reject_reason = EXCLUDED.reject_reason,
            decided_by = EXCLUDED.decided_by,
            decided_at = now()
        """,
        (ticket_id, str(issue_id), tenant_id, decision, clean_edit, clean_reason, decided_by),
    )
    return True


@with_resilience()
async def get_issue_decisions(ticket_id: UUID, tenant_id: UUID) -> dict[str, dict]:
    """Return all per-issue decisions for a ticket, keyed by issue_id."""
    rows = await fetch_all(
        """
        SELECT issue_id, decision, edited_text, reject_reason, decided_by, decided_at
        FROM active_ticket_issue_decisions
        WHERE ticket_id = %s AND tenant_id = %s
        ORDER BY issue_id ASC
        """,
        (ticket_id, tenant_id),
    )
    return {str(r["issue_id"]): r for r in rows}


@with_resilience()
async def get_ticket_send_claim(ticket_id: UUID, tenant_id: UUID) -> dict | None:
    """Fetch the single-send claim row for a ticket, if any."""
    return await fetch_one(
        """
        SELECT ticket_id, tenant_id, status, final_message, final_hash, claimed_by, claimed_at
        FROM active_ticket_claims
        WHERE ticket_id = %s AND tenant_id = %s
        """,
        (ticket_id, tenant_id),
    )


@with_resilience()
async def update_ticket_send_claim_status(ticket_id: UUID, tenant_id: UUID, status: str) -> None:
    """Move the ticket send claim status (claimed / sent / no_send)."""
    await execute(
        """
        UPDATE ticket_send_claims
        SET status = %s
        WHERE ticket_id = %s AND tenant_id = %s
        """,
        (status, ticket_id, tenant_id),
    )


@with_resilience()
async def try_claim_ticket_send(
    ticket_id: UUID,
    tenant_id: UUID,
    status: str,
    final_message: str | None,
    final_hash: str,
    claimed_by: str,
) -> bool:
    """
    Atomically claim the single send for a ticket.
    Only one concurrent request can insert into ticket_send_claims; others get False.
    """
    row = await fetch_one(
        """
        INSERT INTO ticket_send_claims (ticket_id, tenant_id, status, final_message, final_hash, claimed_by)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (ticket_id) DO NOTHING
        RETURNING ticket_id
        """,
        (ticket_id, tenant_id, status, final_message, final_hash, claimed_by),
    )
    return row is not None


@with_resilience()
async def finalize_ticket_send_state(
    ticket_id: UUID,
    tenant_id: UUID,
    ticket_status: str,
    decisions_by_issue: dict[str, dict],
    claim_status: str,
) -> None:
    """Update ticket status, per-issue proposal statuses/edits, and send claim status."""
    await execute(
        "UPDATE tickets SET status = %s WHERE id = %s AND tenant_id = %s",
        (ticket_status, ticket_id, tenant_id),
    )
    await execute(
        "UPDATE ticket_send_claims SET status = %s WHERE ticket_id = %s AND tenant_id = %s",
        (claim_status, ticket_id, tenant_id),
    )
    for issue_id, dec in decisions_by_issue.items():
        new_status = dec["decision"]
        decided_by = dec.get("decided_by", "admin")
        edited = dec.get("edited_text")
        reason = dec.get("reject_reason")
        if edited:
            await execute(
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
                WHERE ticket_id = %s AND issue_id = %s AND tenant_id = %s
                """,
                (new_status, decided_by, reason, edited, edited, edited, ticket_id, str(issue_id), tenant_id),
            )
        else:
            await execute(
                """
                UPDATE proposals
                SET status = %s,
                    decided_by = %s,
                    decided_at = now(),
                    decision_note = %s,
                    updated_at = now()
                WHERE ticket_id = %s AND issue_id = %s AND tenant_id = %s
                """,
                (new_status, decided_by, reason, ticket_id, str(issue_id), tenant_id),
            )
