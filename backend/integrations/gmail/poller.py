import argparse
import asyncio
import logging
import os
import sys
from uuid import UUID

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import psycopg
from dotenv import load_dotenv
from google.auth.exceptions import RefreshError
from langgraph.graph.state import CompiledStateGraph

from graph.graph_builder import build_graph
from graph.graph_executor import execute_normalized_ticket
from integrations.gmail.adapter import GmailAdapter
from integrations.auth_failure import OutboundAuthenticationFailure
from integrations.gmail.auth import get_gmail_service
from integrations.gmail.client import fetch_unread_messages
from tools.database.integrations import mark_integration_needs_reauth, ticket_exists
from tools.database.jobs import enqueue_job
from tools.db_pool import close_db_pool, init_db_pool

load_dotenv()
logger = logging.getLogger(__name__)


class GmailNeedsReauthError(RuntimeError):
    """Raised when the stored Gmail token is expired/revoked and the integration was paused."""


async def _pause_for_reauth(tenant_id: UUID, exc: Exception) -> GmailNeedsReauthError:
    logger.warning("Gmail token expired or revoked; pausing polling | tenant_id=%s", tenant_id)
    await mark_integration_needs_reauth(
        tenant_id,
        "gmail",
        "Gmail token expired or revoked. Reconnect Gmail to resume polling.",
    )
    return GmailNeedsReauthError("Gmail token expired or revoked; integration marked needs_reauth.")


async def poll_once(
    tenant_id: UUID,
    graph: CompiledStateGraph,
    label_name: str | None = None,
    max_results: int = 20,
    unread_only: bool = True,
) -> dict[str, int]:
    """
    Poll the support label and record delivery dispositions through conversation intake.
    """
    from services.tenant_status import is_active_tenant
    if not await is_active_tenant(tenant_id):
        return {"checked": 0, "ingested": 0, "skipped_duplicate": 0, "skipped_filtered": 0}
    try:
        service, integration = await get_gmail_service(tenant_id)
    except RefreshError as exc:
        raise await _pause_for_reauth(tenant_id, exc) from exc

    target_label = label_name or (integration.get("metadata") or {}).get("label", "support")
    own_email = integration.get("external_account_id")

    try:
        messages = await fetch_unread_messages(
            service,
            label_name=target_label,
            max_results=max_results,
            unread_only=unread_only,
        )
    except RefreshError as exc:
        raise await _pause_for_reauth(tenant_id, exc) from exc
    adapter = GmailAdapter(tenant_id=tenant_id)

    stats = {
        "checked": len(messages),
        "ingested": 0,
        "skipped_duplicate": 0,
        "skipped_filtered": 0,
    }

    for raw in messages:
        external_id = raw["id"]
        account = str(integration.get("id") or own_email or "")
        if not account and await ticket_exists(tenant_id, "gmail", external_id):
            from tools.database.inbound_safety import needs_intake_recovery
            if not await needs_intake_recovery(tenant_id, "gmail", external_id):
                logger.info("Skipping already-processed Gmail message %s", external_id)
                stats["skipped_duplicate"] += 1
                continue

        raw = {**raw, "_triax_gmail_account": account, "_triax_gmail_own_email": own_email}
        ticket = adapter.parse_inbound(raw)
        try:
            result = await execute_normalized_ticket(graph, ticket)
            disposition = (result.get("intake_safety") or {}).get("disposition") if isinstance(result, dict) else None
            if disposition in {"ignored", "ignored_spam"}:
                stats["skipped_filtered"] += 1
            elif disposition == "duplicate":
                stats["skipped_duplicate"] += 1
            else:
                stats["ingested"] += 1
        except OutboundAuthenticationFailure as exc:
            await _pause_for_reauth(tenant_id, exc)
            raise
        except RuntimeError as exc:
            if isinstance(exc.__cause__, psycopg.errors.UniqueViolation):
                logger.info("Concurrent duplicate ignored for Gmail message %s", external_id)
                stats["skipped_duplicate"] += 1
            else:
                await enqueue_job(
                    tenant_id=tenant_id,
                    job_type="inbound_ticket",
                    idempotency_key=f"gmail:{account}:{external_id}",
                    payload={"source": "gmail", "raw": raw},
                )
                raise
        except Exception:
            await enqueue_job(
                tenant_id=tenant_id,
                job_type="inbound_ticket",
                idempotency_key=f"gmail:{account}:{external_id}",
                payload={"source": "gmail", "raw": raw},
            )
            raise

    return stats


async def run_poller(
    tenant_id: UUID,
    interval_seconds: int = 30,
    label_name: str | None = None,
    once: bool = False,
    unread_only: bool = True,
) -> None:
    """Simple interval polling loop for Gmail ticket ingestion."""
    await init_db_pool()
    try:
        graph = build_graph()
        while True:
            stats = await poll_once(
                tenant_id=tenant_id,
                graph=graph,
                label_name=label_name,
                unread_only=unread_only,
            )
            logger.info("Gmail poll complete | tenant_id=%s stats=%s", tenant_id, stats)
            print(f"Gmail poll complete: {stats}")
            if once:
                break
            await asyncio.sleep(interval_seconds)
    finally:
        await close_db_pool()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Poll Gmail support label and ingest new tickets.")
    parser.add_argument("--tenant-id", default=os.getenv("TENANT_ID"), help="Tenant UUID")
    parser.add_argument("--label", default=None, help="Gmail label name (defaults to integration metadata)")
    parser.add_argument("--interval", type=int, default=30, help="Polling interval in seconds")
    parser.add_argument("--once", action="store_true", help="Run a single poll cycle and exit")
    parser.add_argument("--all", action="store_true", help="Include read messages in the label")
    args = parser.parse_args()

    if not args.tenant_id:
        raise RuntimeError("Provide --tenant-id or set TENANT_ID in .env")

    asyncio.run(
        run_poller(
            tenant_id=UUID(args.tenant_id),
            interval_seconds=args.interval,
            label_name=args.label,
            once=args.once,
            unread_only=not args.all,
        )
    )
