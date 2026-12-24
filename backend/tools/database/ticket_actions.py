import logging
from typing import Any
from uuid import UUID

from psycopg.types.json import Json

from tools.db_pool import fetch_one, insert_and_return_id, execute
from utils.resilience import with_resilience

logger = logging.getLogger(__name__)


async def update_admitted_ticket(ticket_id, tenant_id, category, urgency):
    await execute(
        """UPDATE tickets SET category = %s, urgency = %s WHERE id = %s AND tenant_id = %s""",
        (category, urgency, ticket_id, tenant_id),
    )


@with_resilience()
async def write_ticket(
    ticket_text: str,
    tenant_id: UUID,
    category: str,
    urgency: str,
    source: str | None = None,
    external_id: str | None = None,
    thread_ref: str | None = None,
    thread_id: str | None = None,
    sender: str | None = None,
    subject: str | None = None,
    source_integration_id: UUID | None = None,
    source_resource_id: UUID | None = None,
    external_ticket_id: str | None = None,
    external_thread_id: str | None = None,
    source_meta: dict[str, Any] | None = None,
):
    try:
        return await insert_and_return_id(
            """
            INSERT INTO tickets (
                body, tenant_id, category, urgency, source, external_id, thread_ref, thread_id,
                sender, subject, source_integration_id, source_resource_id,
                external_ticket_id, external_thread_id, source_meta
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                ticket_text,
                tenant_id,
                category,
                urgency,
                source,
                external_id,
                thread_ref,
                thread_id,
                sender,
                subject,
                source_integration_id,
                source_resource_id,
                external_ticket_id,
                external_thread_id,
                Json(source_meta or {}),
            ),
        )

    except Exception:
        logger.exception(
            "Failed to insert ticket in the database.",
            extra={
                "tenant_id": tenant_id,
                "category": category,
                "urgency": urgency,
            },
        )
        raise


async def write_ticket_issues(ticket_id: UUID, issues: list[dict]):
    """
        Writes one row per issue into ticket_issues. Called once per ticket,
        right after the ticket itself is written, with every issue triage
        found, including whichever one was picked as primary -- so
        ticket_issues is never missing the primary issue's own row.
    """

    try:
        for issue in issues:
            # Persist the intent fields along with the old issue fields.
            await execute(
                """
                    INSERT INTO ticket_issues (
                        ticket_id, category, urgency, summary,
                        intent, smalltalk_kind, source_text, intent_overridden, override_reason
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    ticket_id,
                    issue['category'],
                    issue['urgency'],
                    issue['summary'],
                    # Old callers do not send intent, so default to real_issue.
                    issue.get('intent') or 'real_issue',
                    # Smalltalk kind is optional.
                    issue.get('smalltalk_kind'),
                    # Source text is optional for old callers.
                    issue.get('source_text'),
                    # Override flag defaults to false.
                    bool(issue.get('intent_overridden', False)),
                    # Override reason is optional.
                    issue.get('override_reason'),
                ),
            )

    except Exception:
        logger.exception(
            "Failed to insert ticket_issue in the database.",
            extra={
                "ticket_id": ticket_id,
                "issues": issues,
            },
        )
        raise


@with_resilience()
async def mark_ticket_failed(ticket_id: UUID, tenant_id: UUID, error_msg: str) -> None:
    """Mark a ticket as failed and record last_error, keeping send_failed when a send already failed."""
    await execute(
        """
        UPDATE tickets
        SET status = CASE WHEN status = 'send_failed' THEN 'send_failed' ELSE 'failed' END,
            last_error = %s
        WHERE id = %s AND tenant_id = %s
        """,
        (error_msg[:1000], ticket_id, tenant_id),
    )


@with_resilience()
async def mark_ticket_send_failed(ticket_id: UUID, tenant_id: UUID, error_msg: str) -> None:
    """Record a failed customer send so it is visible under the send_failed ticket filter."""
    await execute(
        """
        UPDATE tickets
        SET status = 'send_failed',
            last_error = %s
        WHERE id = %s AND tenant_id = %s
        """,
        (error_msg[:1000], ticket_id, tenant_id),
    )


@with_resilience()
async def mark_ticket_send_recovered(ticket_id: UUID, tenant_id: UUID) -> None:
    """Clear send_failed after a retried Slack send succeeds."""
    await execute(
        """
        UPDATE tickets
        SET status = CASE WHEN status = 'send_failed' THEN 'resolved' ELSE status END,
            last_error = NULL
        WHERE id = %s AND tenant_id = %s
        """,
        (ticket_id, tenant_id),
    )


@with_resilience()
async def ticket_exists_by_id(ticket_id: UUID, tenant_id: UUID) -> bool:
    row = await fetch_one(
        "SELECT 1 FROM tickets WHERE id = %s AND tenant_id = %s",
        (ticket_id, tenant_id),
    )
    return row is not None


@with_resilience()
async def get_ticket_id_by_external_ticket(
    tenant_id: UUID,
    source_integration_id: UUID,
    external_ticket_id: str,
) -> UUID | None:
    row = await fetch_one(
        """
        SELECT id
        FROM tickets
        WHERE tenant_id = %s
          AND source_integration_id = %s
          AND external_ticket_id = %s
        LIMIT 1
        """,
        (tenant_id, source_integration_id, external_ticket_id),
    )
    return row["id"] if row else None


@with_resilience()
async def update_ticket_thread_for_retry(ticket_id: UUID, tenant_id: UUID, thread_id: str) -> None:
    await execute(
        """
        UPDATE tickets
        SET thread_id = %s
        WHERE id = %s AND tenant_id = %s
        """,
        (thread_id, ticket_id, tenant_id),
    )


@with_resilience()
async def ticket_has_issues(ticket_id: UUID, tenant_id: UUID) -> bool:
    row = await fetch_one(
        """
        SELECT 1
        FROM ticket_issues ti
        JOIN tickets t ON t.id = ti.ticket_id
        WHERE ti.ticket_id = %s AND t.tenant_id = %s
        LIMIT 1
        """,
        (ticket_id, tenant_id),
    )
    return row is not None
