import logging
from uuid import UUID

from tools.db_pool import insert_and_return_id, execute
from utils.resilience import with_resilience

logger = logging.getLogger(__name__)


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
):
    try:
        return await insert_and_return_id(
            """
            INSERT INTO tickets (body, tenant_id, category, urgency, source, external_id, thread_ref, thread_id, sender, subject)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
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
            await execute(
                """
                    INSERT INTO ticket_issues (ticket_id, category, urgency, summary)
                    VALUES (%s, %s, %s, %s)
                """,
                (
                    ticket_id,
                    issue['category'],
                    issue['urgency'],
                    issue['summary'],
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
    """Mark a ticket as failed and record last_error when pipeline execution crashes."""
    await execute(
        """
        UPDATE tickets
        SET status = 'failed',
            last_error = %s
        WHERE id = %s AND tenant_id = %s
        """,
        (error_msg[:1000], ticket_id, tenant_id),
    )
