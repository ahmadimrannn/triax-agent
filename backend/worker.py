import asyncio
import logging
import sys
from datetime import datetime, timezone
from uuid import UUID

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from dotenv import load_dotenv
from googleapiclient.errors import HttpError
from google.auth.exceptions import RefreshError

from connectors.crm_worker import process_crm_note, UncertainCRMWrite
from connectors.provider_health import queue_health_checks, health_check, recover_ticket
from graph.graph_builder import build_graph
from graph.graph_executor import execute_graph, execute_normalized_ticket
from integrations.gmail.poller import GmailNeedsReauthError, poll_once
from integrations.auth_failure import OutboundAuthenticationFailure
from integrations.registry import get_adapter
from integrations.slack.adapter import SlackInboundAdapter
from integrations.slack.client import SlackNeedsReauth, SlackRateLimited, get_slack_client
from integrations.slack.review_message import build_review_message_blocks
from services.review_service import finalize_if_all_decided, get_ticket_review_context
from tools import db_pool
from tools.database.jobs import (
    claim_next_job,
    dead_letter_job,
    fail_or_dead_letter_job,
    mark_job_done,
    requeue_job_after_rate_limit,
)
from tools.database.integrations import mark_integration_needs_reauth
from tools.database.proposals import get_ticket_send_claim
from tools.database.slack import (
    get_slack_integration_by_id,
    touch_slack_review_message,
    upsert_slack_channel_resource,
)
from tools.db_pool import close_db_pool, init_db_pool

load_dotenv()
logger = logging.getLogger(__name__)


async def _process_slack_message_job(graph, tenant_id: UUID, payload: dict) -> None:
    """Turn one Slack message job into a ticket and run the shared pipeline."""
    integration_id = UUID(str(payload["integration_id"]))
    integration = await get_slack_integration_by_id(integration_id)
    if not integration or integration.get("status") != "active" or integration.get("tenant_id") != tenant_id:
        logger.info("Dropping slack_message job; integration is not active | integration_id=%s", integration_id)
        return

    channel_id = str(payload.get("channel_id") or "")
    ts = str(payload.get("ts") or "")
    slack_user_id = str(payload.get("user") or "")
    text = str(payload.get("text") or "")
    if not channel_id or not ts:
        logger.info("Dropping slack_message job; missing channel_id or ts | integration_id=%s", integration_id)
        return

    client = get_slack_client()
    sender_display_name = slack_user_id
    internal_author = False
    identity_email = ""
    identity_team_ok = bool(payload.get("team_id")) and payload.get("team_id") == integration.get("external_account_id")
    try:
        user = await client.users_info(integration_id, slack_user_id)
        internal_author = (
            user.get("team_id") == integration.get("external_account_id")
            and bool(user.get("team_id"))
            and not user.get("is_stranger")
        )
        profile = user.get("profile") or {}
        identity_email = str(profile.get("email") or "")
        display = (
            profile.get("display_name")
            or profile.get("real_name")
            or user.get("real_name")
            or user.get("name")
            or slack_user_id
        )
        sender_display_name = str(display).strip() or slack_user_id
    except (SlackNeedsReauth, SlackRateLimited):
        raise
    except Exception:
        logger.info("Slack users.info failed; using raw user id | integration_id=%s", integration_id)

    channel_name = channel_id
    try:
        channel_info = await client.conversations_info(integration_id, channel_id)
        channel_name = str(channel_info.get("name") or channel_id)
    except (SlackNeedsReauth, SlackRateLimited):
        raise
    except Exception:
        logger.info("Slack conversations.info failed; using channel id | integration_id=%s", integration_id)

    source_resource_id = await upsert_slack_channel_resource(
        tenant_id=tenant_id,
        integration_id=integration_id,
        channel_id=channel_id,
        channel_name=channel_name,
    )
    adapter = SlackInboundAdapter(tenant_id=tenant_id, integration_id=integration_id)
    ticket = adapter.build_ticket_from_job(
        integration_id=integration_id,
        tenant_id=tenant_id,
        channel_id=channel_id,
        ts=ts,
        slack_user_id=slack_user_id,
        text=text,
        sender_display_name=sender_display_name,
        channel_name=channel_name,
        source_resource_id=source_resource_id,
        safety_flags=payload.get("safety_flags"),
        thread_ts=payload.get("thread_ts"),
        event_ts=payload.get("event_ts"),
        excluded_reason=payload.get("excluded_reason"),
        internal_author=internal_author,
    )
    ticket.safety_context["identity_facts"] = {
        "identifier_type": "slack_id", "value": f"{payload.get('team_id')}:{slack_user_id}" if payload.get("team_id") and slack_user_id else "",
        "proof_source": "slack_signed" if identity_team_ok else None,
        "email": identity_email,
    }
    await execute_normalized_ticket(graph, ticket)


async def _process_slack_review_refresh_job(graph, tenant_id: UUID, payload: dict) -> None:
    """Finalize the ticket when all issues are decided, then chat.update the Slack review message."""
    ticket_id = UUID(str(payload["ticket_id"]))
    result = await finalize_if_all_decided(
        ticket_id=ticket_id,
        tenant_id=tenant_id,
        graph=graph,
        decided_by="slack_refresh",
        idempotent=True,
    )

    context = await get_ticket_review_context(ticket_id, tenant_id)
    if not context:
        return
    review_message = context.get("review_message")
    if not review_message:
        return

    ticket = context["ticket"]
    proposals = context["proposals"]
    decisions = context["decisions"]
    claim = await get_ticket_send_claim(ticket_id, tenant_id)
    claim_status = (claim or {}).get("status")

    reply_sent_at = None
    finalized_no_send = False
    if claim_status == "sent" or result.get("sent"):
        reply_sent_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    elif claim_status == "no_send":
        finalized_no_send = True

    issues = [
        {
            "issue_id": str(p.get("issue_id")),
            "category": p.get("category"),
            "summary": p.get("summary"),
            "urgency": p.get("urgency"),
        }
        for p in proposals
    ]
    draft_results = [
        {
            "issue_id": str(p.get("issue_id")),
            "draft_text": p.get("draft_text") or "",
            "grounding_status": p.get("grounding_status"),
        }
        for p in proposals
    ]
    state = {
        "ticket_id": str(ticket_id),
        "ticket_text": ticket.get("ticket_text") or ticket.get("body") or "",
        "issues": issues,
        "draft_results": draft_results,
        "decisions_by_issue": decisions,
        "reply_sent_at": reply_sent_at,
        "finalized_no_send": finalized_no_send,
    }
    if proposals:
        state.update(turn_id=proposals[0].get("turn_id"), turn_revision=proposals[0].get("turn_revision"))
    blocks, fallback = build_review_message_blocks(state)

    integration_id = review_message.get("integration_id") or ticket.get("source_integration_id")
    if not integration_id:
        return
    await get_slack_client().update_message(
        integration_id=integration_id,
        channel=review_message["channel_id"],
        message_ts=review_message["message_ts"],
        text=fallback,
        blocks=blocks,
    )
    await touch_slack_review_message(ticket_id, tenant_id)


async def process_one_job(graph, job: dict) -> None:
    job_id: UUID = job["id"]
    tenant_id: UUID = job["tenant_id"]
    job_type: str = job["job_type"]
    payload: dict = job.get("payload") or {}
    from services.tenant_status import is_active_tenant
    if not await is_active_tenant(tenant_id):
        return

    try:
        if job_type == "inbound_ticket":
            source = payload["source"]
            raw = payload["raw"]
            adapter = get_adapter(source, tenant_id)
            ticket = adapter.parse_inbound(raw)
            await execute_normalized_ticket(graph, ticket)
        elif job_type == "webhook_signed":
            adapter = get_adapter("webhook", tenant_id)
            raw = payload["raw"]
            ticket = adapter.parse_inbound(raw)
            # A signed sender cannot choose a server-side callback URL.
            ticket.metadata.pop("callback_url", None)
            ticket.safety_context["identity_facts"] = {
                "identifier_type": "external_id", "value": str(raw.get("customer_id") or ""),
                "system": str(payload["system"]), "proof_source": "webhook_signed",
            }
            await execute_normalized_ticket(graph, ticket)
        elif job_type == "process_ticket":
            await execute_graph(
                graph=graph,
                ticket_text=payload["ticket_text"],
                tenant_id=tenant_id,
                thread_id=payload.get("thread_id"),
            )
        elif job_type == "connector_health":
            await health_check(tenant_id, UUID(payload["connector_id"]))
        elif job_type == "connector_recover":
            await recover_ticket(graph, tenant_id, payload)
        elif job_type == "crm_note":
            await process_crm_note(tenant_id, payload)
        elif job_type == "action_recheck":
            from actions.execution import recheck_action
            await recheck_action(tenant_id, UUID(payload["action_id"]), attempt=int(payload.get("attempt", 1)),
                                 cycle=payload.get("cycle"))
        elif job_type == "action_dispatch":
            from actions.checkpoint import action_wait_ready
            from actions.execution import dispatch_action, _finish
            action_id = UUID(payload["action_id"])
            row = await db_pool.fetch_one("SELECT status, expires_at FROM action_proposals WHERE tenant_id = %s AND id = %s",
                                          (tenant_id, action_id))
            if row and row["status"] == "approved" and row["expires_at"] <= datetime.now(timezone.utc):
                await _finish(tenant_id, action_id, "approved", "expired", result={"reason": "approval_expired"})
            elif row and row["status"] == "approved":
                if not await action_wait_ready(graph, tenant_id, action_id):
                    await requeue_job_after_rate_limit(job_id, tenant_id, 30)
                    return
                await dispatch_action(tenant_id, action_id)
        elif job_type == "action_retry_dispatch":
            from actions.checkpoint import action_wait_ready
            from actions.execution import dispatch_action
            action_id = UUID(payload["action_id"])
            row = await db_pool.fetch_one("SELECT status, provider_attempt_started_at FROM action_proposals WHERE tenant_id = %s AND id = %s",
                                          (tenant_id, action_id))
            if row and row["status"] == "executing" and row["provider_attempt_started_at"] is None:
                if not await action_wait_ready(graph, tenant_id, action_id):
                    await requeue_job_after_rate_limit(job_id, tenant_id, 30)
                    return
                await dispatch_action(tenant_id, action_id, authorized_retry=True)
        elif job_type == "action_resume":
            from actions.checkpoint import resume_action
            action_id = UUID(payload["action_id"])
            if not await resume_action(graph, tenant_id, action_id):
                row = await db_pool.fetch_one("""SELECT 1 FROM action_proposals a JOIN procedure_runs r
                    ON r.tenant_id = a.tenant_id AND r.id = a.run_id AND r.current_step_id = a.step_id
                    WHERE a.tenant_id = %s AND a.id = %s AND r.status = 'waiting_approval'""", (tenant_id, action_id))
                if row:
                    await requeue_job_after_rate_limit(job_id, tenant_id, 30)
                    return
        elif job_type == "gmail_poll":
            await poll_once(tenant_id=tenant_id, graph=graph)
        elif job_type == "slack_message":
            await _process_slack_message_job(graph, tenant_id, payload)
        elif job_type == "action_slack_refresh":
            from integrations.slack.action_message import refresh_action_message
            await refresh_action_message(tenant_id, UUID(payload["action_id"]))
        elif job_type == "slack_review_refresh":
            await _process_slack_review_refresh_job(graph, tenant_id, payload)
        else:
            raise ValueError(f"Unknown job_type: {job_type}")

        await mark_job_done(job_id, tenant_id)
    except UncertainCRMWrite as exc:
        await dead_letter_job(job_id, tenant_id, str(exc))
    except SlackRateLimited as exc:
        logger.warning(
            "Slack rate limited; requeueing job without burning an attempt | job_id=%s tenant_id=%s retry_after=%s",
            job_id,
            tenant_id,
            exc.retry_after,
        )
        await requeue_job_after_rate_limit(job_id, tenant_id, exc.retry_after)
    except OutboundAuthenticationFailure as exc:
        if exc.provider == "gmail":
            await mark_integration_needs_reauth(tenant_id, "gmail", "Gmail authentication failed; reconnect Gmail.")
        await dead_letter_job(job_id, tenant_id, str(exc))
    except (SlackNeedsReauth, GmailNeedsReauthError) as exc:
        logger.warning("Integration needs reauth; dead-lettering job | job_id=%s tenant_id=%s error=%s", job_id, tenant_id, exc)
        await dead_letter_job(job_id, tenant_id, f"{type(exc).__name__}: {exc}")
    except (HttpError, RefreshError) as exc:
        is_gmail_auth = job_type == "gmail_poll" and (
            (isinstance(exc, HttpError) and getattr(exc.resp, "status", None) == 401)
            or (isinstance(exc, RefreshError) and "invalid_grant" in str(exc).lower())
        )
        if is_gmail_auth:
            await mark_integration_needs_reauth(tenant_id, "gmail", "Gmail authentication failed; reconnect Gmail.")
            await dead_letter_job(job_id, tenant_id, f"{type(exc).__name__}: {exc}")
        else:
            await fail_or_dead_letter_job(job_id, tenant_id, f"{type(exc).__name__}: {exc}")
    except Exception as exc:
        logger.exception("Job failed | job_id=%s tenant_id=%s job_type=%s", job_id, tenant_id, job_type)
        outcome = await fail_or_dead_letter_job(job_id, tenant_id, f"{type(exc).__name__}: {exc}")
        if job_type == "crm_note" and outcome == "dead_letter":
            await db_pool.execute("""UPDATE crm_writebacks SET status = 'dead_letter', updated_at = now()
                WHERE tenant_id = %s AND ticket_id = %s AND connector_id = %s AND status = 'retryable'""",
                (tenant_id, payload.get("ticket_id"), payload.get("connector_id")))


async def _active_gmail_tenants() -> list[UUID]:
    rows = await db_pool.fetch_all(
        """
        SELECT DISTINCT i.tenant_id
        FROM integrations i JOIN tenants t ON t.id = i.tenant_id
        WHERE i.provider = 'gmail' AND i.status = 'active' AND t.status = 'active'
        """
    )
    return [r["tenant_id"] for r in rows]


async def run_worker(poll_interval: float = 2.0, gmail_interval: float = 30.0) -> None:
    await init_db_pool()
    graph = build_graph()
    last_gmail_poll = 0.0
    last_safety_prune = 0.0
    last_connector_check = 0.0
    last_procedure_expiry = 0.0
    last_action_recovery = 0.0

    socket_task = None
    try:
        from config.slack_config import get_slack_settings

        settings = get_slack_settings()
        if settings.enabled and settings.socket_mode:
            from integrations.slack.socket_mode import run_socket_mode

            socket_task = asyncio.create_task(run_socket_mode(), name="slack-socket-mode")
            logger.info("Slack Socket Mode listener started")
    except Exception:
        logger.exception("Failed to start Slack Socket Mode listener")

    try:
        while True:
            now = asyncio.get_running_loop().time()
            if now - last_action_recovery >= 60:
                last_action_recovery = now
                try:
                    from actions.execution import recover_stale_actions
                    from psycopg.errors import UndefinedColumn, UndefinedTable
                    try:
                        await recover_stale_actions()
                    except (UndefinedColumn, UndefinedTable):
                        pass
                except Exception:
                    logger.exception("Action recovery failed")
            if now - last_procedure_expiry >= 60:
                last_procedure_expiry = now
                try:
                    from procedures.storage import expire_customer_waits
                    from psycopg.errors import UndefinedColumn, UndefinedTable
                    try:
                        await expire_customer_waits()
                    except (UndefinedTable, UndefinedColumn):
                        pass  # Procedure migrations have not been installed yet.
                except Exception:
                    logger.exception("Procedure wait expiry failed")
            if now - last_safety_prune >= 3600:
                last_safety_prune = now
                try:
                    from tools.database.inbound_safety import prune_inactive_buckets

                    await prune_inactive_buckets()
                except Exception:
                    logger.exception("Inbound safety bucket cleanup failed")
            if now - last_connector_check >= 3600:
                last_connector_check = now
                try:
                    await queue_health_checks()
                except Exception:
                    logger.exception("Connector health scheduling failed")
            job = await claim_next_job()
            if job:
                await process_one_job(graph, job)
                continue

            now = asyncio.get_running_loop().time()
            if now - last_gmail_poll >= gmail_interval:
                last_gmail_poll = now
                for tid in await _active_gmail_tenants():
                    try:
                        await poll_once(tenant_id=tid, graph=graph)
                    except GmailNeedsReauthError as exc:
                        logger.warning("Gmail polling paused until reconnect | tenant_id=%s: %s", tid, exc)
                    except Exception:
                        logger.exception("Scheduled Gmail poll failed | tenant_id=%s", tid)

            await asyncio.sleep(poll_interval)
    finally:
        if socket_task is not None:
            socket_task.cancel()
            await asyncio.gather(socket_task, return_exceptions=True)
        await close_db_pool()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(run_worker())
