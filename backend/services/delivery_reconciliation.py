"""Look up a reserved reply in its authorized provider thread."""

import asyncio
import logging
from uuid import UUID, uuid4

from googleapiclient.errors import HttpError

from integrations.gmail.adapter import _collect_parts
from integrations.gmail.auth import get_gmail_service
from integrations.base import NormalizedTicket
from integrations.slack.client import get_slack_client
from config.tenant_config import get_tenant_config
from graph.inbound_safety import unsafe_reply_reasons
from tools.database.conversations import (
    find_unconfirmed_delivery, finish_turn_send, reserve_delivery_retry, save_delivery_reconciliation, read_evidence_chunks,
)
from tools.database.inbound_safety import _key
from tools.database.slack import get_slack_integration_by_id

logger = logging.getLogger(__name__)


def _same_body(actual, expected):
    return actual.replace("\r\n", "\n").strip() == expected.replace("\r\n", "\n").strip()


async def _gmail_matches(tenant_id, claim, route):
    service, integration = await get_gmail_service(tenant_id)
    account = integration.get("id") or integration.get("external_account_id")
    if not account or _key("gmail", str(account)) != claim["safety_source_scope"]:
        return [], False
    thread_id = route["thread_ref"]
    provider_id = claim["provider_message_id"]
    users = service.users()
    if provider_id:
        try:
            item = await asyncio.to_thread(users.messages().get(userId="me", id=provider_id, format="full").execute)
        except HttpError as exc:
            if exc.resp.status == 404:
                return [], True
            raise
        messages = [item]
    else:
        thread = await asyncio.to_thread(users.threads().get(userId="me", id=thread_id, format="full").execute)
        messages = thread.get("messages", [])
    matches = []
    oldest = int(claim["claimed_at"].timestamp() * 1000) - 2000
    for message in messages:
        if message.get("threadId") != thread_id or "SENT" not in message.get("labelIds", []):
            continue
        parts = []
        _collect_parts(message.get("payload", {}), "text/plain", parts)
        if message.get("id") and (provider_id or (
            int(message.get("internalDate") or "0") >= oldest
            and _same_body("\n".join(parts), claim["final_message"])
        )):
            matches.append(str(message["id"]))
    return matches, True


async def _slack_matches(tenant_id, claim, route):
    integration_id = UUID(route["source_integration_id"])
    integration = await get_slack_integration_by_id(integration_id)
    if not integration or integration["tenant_id"] != tenant_id or integration["status"] != "active":
        return [], False
    bot_user = (integration.get("metadata") or {}).get("bot_user_id")
    if not bot_user:
        return [], False
    provider_id = claim["provider_message_id"]
    oldest = provider_id or str(claim["claimed_at"].timestamp() - 2)
    response = await get_slack_client().thread_replies(
        integration_id, route["source_meta"]["channel_id"], route["thread_ref"], oldest, latest=provider_id,
    )
    matches = [
        str(item["ts"]) for item in response.get("messages", []) if item.get("ts") and item.get("user") == bot_user
        and (
            item["ts"] == provider_id if provider_id else _same_body(item.get("text") or "", claim["final_message"])
        )
    ]
    complete = not response.get("has_more") and not (response.get("response_metadata") or {}).get("next_cursor")
    return matches, complete


async def lookup_delivery(ticket_id, tenant_id, turn_id):
    claim = await find_unconfirmed_delivery(ticket_id, tenant_id, turn_id)
    if not claim:
        return None
    route = claim["delivery_route"]
    source = route.get("source")
    matches, complete = [], False
    try:
        if route.get("thread_ref") and source == "gmail":
            matches, complete = await asyncio.wait_for(_gmail_matches(tenant_id, claim, route), 20)
        elif route.get("thread_ref") and source == "slack":
            matches, complete = await asyncio.wait_for(_slack_matches(tenant_id, claim, route), 20)
    except Exception as exc:
        logger.warning("Delivery lookup unavailable | turn_id=%s source=%s error=%s", turn_id, source, type(exc).__name__)
    status = "ambiguous" if len(matches) > 1 else "inconclusive"
    if complete:
        status = "found" if len(matches) == 1 else "no_match" if not matches else "ambiguous"
    evidence = {
        "status": status, "candidate_ids": matches, "provider_message_id": matches[0] if status == "found" else None,
        "lookup_id": str(uuid4()),
    }
    saved = await save_delivery_reconciliation(ticket_id, tenant_id, turn_id, claim["attempt_no"], evidence)
    return saved["reconciliation"] if saved else None


async def confirm_delivery(ticket_id, tenant_id, turn_id, provider_message_id, reviewer):
    claim = await find_unconfirmed_delivery(ticket_id, tenant_id, turn_id)
    if not claim or not claim["delivery_route"].get("source"):
        return False
    return await finish_turn_send(
        {**claim["delivery_route"], "ticket_id": ticket_id, "tenant_id": tenant_id,
         "turn_id": turn_id, "turn_revision": claim["revision"], "attempt_no": claim["attempt_no"]},
        claim["final_message"], provider_message_id, confirmed_by=reviewer,
    )


async def retry_delivery(ticket_id, tenant_id, turn_id, lookup_id, reviewer):
    from graph.assembler import assemble_ticket_reply, customer_name
    from graph.language import latin_language_conflict, non_english_send_hold
    claim = await find_unconfirmed_delivery(ticket_id, tenant_id, turn_id)
    route = claim["delivery_route"] if claim else {}
    source = route.get("source")
    if source not in {"gmail", "slack"} or not route.get("external_id") or not route.get("sender"):
        return {"sent": False, "reason": "retry_unavailable"}
    cfg = await get_tenant_config(tenant_id)
    if cfg.mode == "shadow":
        return {"sent": False, "reason": "shadow_mode"}
    if not cfg.auto_send_non_english and not claim.get("trigger_message_body"):
        return {"sent": False, "reason": "language_unsure"}
    if latin_language_conflict(claim.get("trigger_message_body") or "", route.get("language")):
        return {"sent": False, "reason": "language_unsure"}
    if non_english_send_hold(claim.get("trigger_message_body") or "", route.get("language"), cfg.model_dump()):
        return {"sent": False, "reason": "non_english_review_only"}
    style_reasons = []
    fingerprints = []
    evidence = await read_evidence_chunks(tenant_id, route.get("evidence_chunk_ids") or [])
    assemble_ticket_reply([], {}, {}, cfg.model_dump(), language=route.get("language"),
                          violations=style_reasons, preassembled_reply=claim["final_message"], fingerprints=fingerprints,
                          evidence=evidence, name=customer_name(route.get("sender")))
    if style_reasons:
        return {"sent": False, "reason": style_reasons[0]}
    if claim.get("final_hash") != fingerprints[0]:
        return {"sent": False, "reason": "draft_hash_mismatch"}
    if unsafe_reply_reasons(claim["final_message"], route["sender"]):
        return {"sent": False, "reason": "reply_failed_safety"}
    ticket = NormalizedTicket(
        tenant_id=tenant_id, source=source, external_id=route["external_id"], thread_ref=route["thread_ref"],
        external_thread_id=route["thread_ref"], sender=route["sender"], subject=route.get("subject") or "",
        body=claim["final_message"], metadata=route.get("ticket_meta") or {},
        source_integration_id=route.get("source_integration_id"), source_meta=route.get("source_meta") or {},
        safety_context={"account": route.get("mailbox_account")},
    )
    reservation, blocked = await reserve_delivery_retry(ticket_id, tenant_id, turn_id, lookup_id, reviewer,
                                                         claim["final_message"], fingerprints[0])
    if not reservation:
        return {"sent": False, "reason": blocked}
    provider_id = None
    try:
        from graph.nodes.auto_send import auto_send_node
        provider_id = await auto_send_node({}, _reserved_retry=(ticket, reservation["final_message"]))
    except Exception as exc:
        logger.warning("Retried delivery uncertain | turn_id=%s error=%s", turn_id, type(exc).__name__)
    await finish_turn_send(
        {**route, "ticket_id": ticket_id, "tenant_id": tenant_id,
         "turn_id": turn_id, "turn_revision": reservation["revision"], "attempt_no": 2},
        reservation["final_message"], provider_id,
    )
    return {"sent": bool(provider_id), "reason": None if provider_id else "delivery_uncertain"}
