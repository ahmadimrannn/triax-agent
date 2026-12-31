"""Shared Slack payload handlers used by both HTTP webhooks and Socket Mode."""

import json
import logging
from uuid import UUID

from integrations.slack.adapter import SlackInboundAdapter
from integrations.slack.client import (
    SlackApiError,
    SlackNeedsReauth,
    SlackRateLimited,
    get_slack_client,
)
from integrations.slack.review_message import APPROVE_ACTION_ID, REJECT_ACTION_ID
from services.review_service import (
    ReviewDecisionError,
    enqueue_slack_review_refresh,
    submit_issue_decision,
)
from tools import db_pool
from tools.database.inbound_events import record_slack_message_event_and_job
from tools.database.proposals import get_ticket_send_claim
from tools.database.slack import (
    get_active_slack_integration_by_team_id,
    mark_slack_integration_disconnected,
)

logger = logging.getLogger(__name__)


def ephemeral_response(text: str) -> dict:
    return {"response_type": "ephemeral", "replace_original": False, "text": text}


async def handle_slack_event_payload(payload: dict) -> dict:
    """Process one Events API payload (HTTP body or Socket Mode payload)."""
    if not isinstance(payload, dict):
        return {"ok": True}

    payload_type = payload.get("type")
    if payload_type == "url_verification":
        return {"challenge": payload.get("challenge", "")}
    if payload_type != "event_callback":
        return {"ok": True}

    team_id = str(payload.get("team_id") or "").strip()
    integration = await get_active_slack_integration_by_team_id(team_id)
    if not integration:
        logger.info("Ignoring Slack event for unknown or inactive workspace")
        return {"ok": True, "ignored": "unknown_team_id"}

    from services.tenant_status import is_active_tenant
    if not await is_active_tenant(integration["tenant_id"]):
        return {"ok": True, "ignored": "workspace_unavailable"}
    event = payload.get("event") or {}
    if not isinstance(event, dict):
        return {"ok": True}

    event_type = event.get("type")
    if event_type in {"app_uninstalled", "tokens_revoked"}:
        await mark_slack_integration_disconnected(
            integration["id"], integration["tenant_id"], reason=str(event_type)
        )
        return {"ok": True}

    if event_type not in {"message", "app_mention"}:
        return {"ok": True}

    meta = integration.get("metadata") or {}
    edited = event.get("message") if event.get("subtype") == "message_changed" else None
    message = event
    if isinstance(edited, dict):
        message = {**edited, "channel": event.get("channel"), "channel_type": event.get("channel_type")}
    filter_payload = {**payload, "event": {**message, "type": "message"}}
    skip, _reason = SlackInboundAdapter.should_skip_event(
        filter_payload,
        bot_user_id=str(meta.get("bot_user_id") or ""),
        review_channel_id=meta.get("review_channel_id"),
        allow_thread_replies=True,
    )
    supported_bot = (
        skip and _reason == "bot_or_subtype" and bool(event.get("bot_id"))
        and event.get("subtype") in {None, "bot_message"}
        and event.get("channel_type") in {"channel", "group"}
        and event.get("channel") != meta.get("review_channel_id")
        and not event.get("thread_ts")
    )
    if skip and not supported_bot:
        return {"ok": True}

    channel_id = str(event.get("channel") or "")
    ts = str(message.get("ts") or "")
    thread_ts = str(message.get("thread_ts") or "")
    event_ts = str(event.get("event_ts") or event.get("ts") or "") if edited else ts
    user_id = str(message.get("user") or "")
    from graph.inbound_safety import MAX_TICKET_TEXT

    text = str(message.get("text") or "")[:MAX_TICKET_TEXT + 1]
    if not channel_id or not ts or not event_ts or (edited and event_ts == ts):
        return {"ok": True}

    inserted = await record_slack_message_event_and_job(
        tenant_id=integration["tenant_id"],
        integration_id=integration["id"],
        team_id=team_id,
        channel_id=channel_id,
        ts=ts,
        user_id=user_id,
        text=text,
        **({"safety_flags": ["automated_reply"]} if supported_bot else {}),
        **({"thread_ts": thread_ts} if thread_ts and thread_ts != ts else {}),
        **({"event_ts": event_ts, "excluded_reason": "slack_message_edit"} if edited else {}),
    )
    if not inserted:
        return {"ok": True, "duplicate": True}
    return {"ok": True}


async def _handle_slack_block_actions(payload: dict, integration: dict) -> dict:
    tenant_id = integration["tenant_id"]
    meta = integration.get("metadata") or {}
    review_channel_id = str(meta.get("review_channel_id") or "")
    approvers = set(meta.get("approver_slack_user_ids") or [])
    channel_id = str((payload.get("channel") or {}).get("id") or "")
    user_id = str((payload.get("user") or {}).get("id") or "")

    if not review_channel_id or channel_id != review_channel_id:
        return ephemeral_response("You can't review this")
    if not user_id or user_id not in approvers:
        return ephemeral_response("You can't review this")

    actions = payload.get("actions") or []
    action = next(
        (a for a in actions if a.get("action_id") in {APPROVE_ACTION_ID, REJECT_ACTION_ID}),
        None,
    )
    if not action:
        return {"ok": True}

    try:
        value = json.loads(action.get("value") or "{}")
        ticket_id = UUID(str(value["ticket_id"]))
        issue_id = str(value["issue_id"])
    except Exception:
        return ephemeral_response("You can't review this")

    ticket = await db_pool.fetch_one(
        """
        SELECT id, tenant_id, source, source_integration_id, external_thread_id
        FROM tickets
        WHERE id = %s AND tenant_id = %s
        """,
        (ticket_id, tenant_id),
    )
    if not ticket:
        return ephemeral_response("You can't review this")

    issue_row = await db_pool.fetch_one(
        """
        SELECT 1
        FROM active_ticket_proposals
        WHERE ticket_id = %s AND issue_id = %s AND tenant_id = %s
        LIMIT 1
        """,
        (ticket_id, issue_id, tenant_id),
    )
    if not issue_row:
        return ephemeral_response("That issue does not belong to this ticket")

    claim = await get_ticket_send_claim(ticket_id, tenant_id)
    if claim and claim.get("status") in {"sent", "no_send"}:
        await enqueue_slack_review_refresh(ticket_id, tenant_id)
        return ephemeral_response("Already sent")

    action_id = action.get("action_id")
    decided_by = f"slack:{user_id}"

    if action_id == APPROVE_ACTION_ID:
        try:
            await submit_issue_decision(
                ticket_id=ticket_id,
                issue_id=issue_id,
                tenant_id=tenant_id,
                action="approve",
                decided_by=decided_by,
                **({"review_ref": value["review_ref"]} if value.get("review_ref") else {}),
            )
        except ReviewDecisionError as exc:
            return ephemeral_response(exc.detail)
        await enqueue_slack_review_refresh(ticket_id, tenant_id)
        return {"ok": True}

    trigger_id = str(payload.get("trigger_id") or "")
    message_ts = str((payload.get("message") or {}).get("ts") or "")
    private_metadata = json.dumps(
        {
            "ticket_id": str(ticket_id),
            "issue_id": issue_id,
            "channel_id": channel_id,
            "message_ts": message_ts,
            **({"review_ref": value["review_ref"]} if value.get("review_ref") else {}),
        }
    )
    view = {
        "type": "modal",
        "callback_id": "triax_reject_modal",
        "title": {"type": "plain_text", "text": "Reject issue"},
        "submit": {"type": "plain_text", "text": "Reject"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "private_metadata": private_metadata,
        "blocks": [
            {
                "type": "input",
                "block_id": "reason_block",
                "label": {"type": "plain_text", "text": "Reason"},
                "element": {
                    "type": "plain_text_input",
                    "action_id": "reason_input",
                    "multiline": True,
                    "placeholder": {"type": "plain_text", "text": "Why is this issue rejected?"},
                },
            }
        ],
    }
    try:
        await get_slack_client().open_modal(integration["id"], trigger_id, view)
    except SlackNeedsReauth:
        return ephemeral_response("Slack needs to be reconnected.")
    except SlackRateLimited as exc:
        return ephemeral_response(f"Slack is busy; try again in {exc.retry_after}s.")
    except SlackApiError as exc:
        return ephemeral_response(f"Could not open the reject form: {exc.error}")
    return {"ok": True}


async def _handle_slack_view_submission(payload: dict, integration: dict) -> dict | None:
    view = payload.get("view") or {}
    user_id = str((payload.get("user") or {}).get("id") or "")
    meta = integration.get("metadata") or {}
    approvers = set(meta.get("approver_slack_user_ids") or [])
    review_channel_id = str(meta.get("review_channel_id") or "")

    try:
        private = json.loads(view.get("private_metadata") or "{}")
        ticket_id = UUID(str(private["ticket_id"]))
        issue_id = str(private["issue_id"])
        channel_id = str(private.get("channel_id") or "")
    except Exception:
        return None

    if not user_id or user_id not in approvers or channel_id != review_channel_id:
        return None

    values = ((view.get("state") or {}).get("values") or {}).get("reason_block") or {}
    reason = str((values.get("reason_input") or {}).get("value") or "").strip()
    if not reason:
        return {"response_action": "errors", "errors": {"reason_block": "Please enter a reason."}}

    tenant_id = integration["tenant_id"]
    ticket = await db_pool.fetch_one(
        "SELECT id FROM tickets WHERE id = %s AND tenant_id = %s",
        (ticket_id, tenant_id),
    )
    if not ticket:
        return None
    issue_row = await db_pool.fetch_one(
        """
        SELECT 1 FROM active_ticket_proposals
        WHERE ticket_id = %s AND issue_id = %s AND tenant_id = %s
        LIMIT 1
        """,
        (ticket_id, issue_id, tenant_id),
    )
    if not issue_row:
        return None

    try:
        await submit_issue_decision(
            ticket_id=ticket_id,
            issue_id=issue_id,
            tenant_id=tenant_id,
            action="reject",
            decided_by=f"slack:{user_id}",
            reject_reason=reason,
            **({"review_ref": private["review_ref"]} if private.get("review_ref") else {}),
        )
    except ReviewDecisionError as exc:
        if exc.status_code == 409:
            await enqueue_slack_review_refresh(ticket_id, tenant_id)
            return None
        return {"response_action": "errors", "errors": {"reason_block": exc.detail}}

    await enqueue_slack_review_refresh(ticket_id, tenant_id)
    return None


async def handle_slack_interaction_payload(payload: dict, *, signed_http: bool = False) -> dict | None:
    """Process one interactive payload (HTTP body or Socket Mode payload)."""
    team_id = str((payload.get("team") or {}).get("id") or payload.get("team_id") or "").strip()
    integration = await get_active_slack_integration_by_team_id(team_id)
    if not integration:
        return {"ok": True}

    from services.tenant_status import is_active_tenant
    if not await is_active_tenant(integration["tenant_id"]):
        return {"ok": True}
    payload_type = payload.get("type")
    if payload_type == "block_actions":
        actions = payload.get("actions") or []
        action = next((item for item in actions if item.get("action_id") in {"triax_action_approve", "triax_action_reject"}), None)
        if action:
            if not signed_http or len(actions) != 1:
                return ephemeral_response("Action approval requires a signed Slack request.")
            return await _approve_action_from_slack(payload, integration, action)
        return await _handle_slack_block_actions(payload, integration)
    if payload_type == "view_submission":
        return await _handle_slack_view_submission(payload, integration)
    return {"ok": True}


async def _approve_action_from_slack(payload: dict, integration: dict, action: dict) -> dict:
    from actions.approval import ActionApprovalError, approve_action, reject_action
    user_id = str((payload.get("user") or {}).get("id") or "")
    channel_id = str((payload.get("channel") or {}).get("id") or "")
    settings = integration.get("metadata") or {}
    if (not user_id or user_id not in set(settings.get("approver_slack_user_ids") or [])
            or not channel_id or channel_id != str(settings.get("review_channel_id") or "")):
        return ephemeral_response("You cannot approve this action.")
    try:
        action_id = UUID(str(action.get("value") or ""))
        user = await get_slack_client().users_info(integration["id"], user_id)
        if (str(user.get("id") or "") != user_id or user.get("is_email_confirmed") is not True
                or str(user.get("team_id") or "") != str((payload.get("team") or {}).get("id") or "")
                or user.get("is_stranger") or user.get("is_external")
                or user.get("deleted") or user.get("is_bot") or user.get("is_app_user")):
            return ephemeral_response("A verified dashboard account is required.")
        email = str((user.get("profile") or {}).get("email") or "").strip().lower()
        if not email:
            return ephemeral_response("A verified dashboard account is required.")
        admin = await db_pool.fetch_one("""SELECT id FROM tenant_admins WHERE tenant_id = %s
            AND lower(email) = %s AND role IN ('reviewer', 'admin', 'owner')""",
            (integration["tenant_id"], email))
        if not admin:
            return ephemeral_response("A verified dashboard account is required.")
        if action.get("action_id") == "triax_action_reject":
            await reject_action(integration["tenant_id"], action_id, admin["id"])
            return ephemeral_response("Action rejected.")
        await approve_action(integration["tenant_id"], action_id, admin["id"])
        return ephemeral_response("Action approved.")
    except (ValueError, ActionApprovalError, SlackApiError):
        return ephemeral_response("The action could not be approved.")
