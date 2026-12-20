import logging

from graph.assembler import message_fingerprint
from graph.gate import verify_approval
from graph.state.state import AgentState
from integrations.base import NormalizedTicket
from integrations.registry import ADAPTER_REGISTRY, get_adapter
from tools import db_pool
from tools.database.outbound_log import log_outbound_send
from tools.database.proposals import (
    get_ticket_send_claim,
    try_claim_ticket_send,
    update_ticket_send_claim_status,
)
from tools.database.ticket_actions import (
    mark_ticket_send_failed,
    mark_ticket_send_recovered,
    ticket_exists_by_id,
)

logger = logging.getLogger(__name__)


async def auto_send_node(state: AgentState):
    verify_approval(state)

    mode = (state.get("tenant_config") or {}).get("mode", "auto")
    if mode == "shadow":
        logger.info("Shadow mode suppressed auto-send | ticket_id=%s", state.get("ticket_id"))
        return {
            "auto_send_reason": "Shadow mode: would have auto-sent (suppressed)"
        }

    source = state.get("source")
    tenant_id = state.get("tenant_id")
    ticket_id = state.get("ticket_id")
    draft_results = state.get("draft_results") or []

    if state.get("final_reply_text") is not None:
        reply_text = str(state["final_reply_text"]).strip()
    else:
        reply_text = "\n\n".join(
            (d.get("draft_text") or "").strip()
            for d in draft_results
            if (d.get("draft_text") or "").strip()
        )

    if source and source in ADAPTER_REGISTRY and reply_text and state.get("external_id"):
        ticket_meta = dict(state.get("ticket_meta") or {})
        source_meta = dict(state.get("source_meta") or {})
        source_integration_id = state.get("source_integration_id")
        if source_integration_id is not None:
            ticket_meta.setdefault("integration_id", str(source_integration_id))
        ticket = NormalizedTicket(
            tenant_id=tenant_id,
            source=source,
            external_id=state["external_id"],
            thread_ref=state.get("thread_ref") or state.get("external_thread_id"),
            sender=state.get("sender") or "unknown",
            subject=state.get("subject") or "",
            body=state.get("ticket_text") or "",
            has_attachments=bool(state.get("has_attachments")),
            metadata=ticket_meta,
            source_integration_id=source_integration_id,
            source_resource_id=state.get("source_resource_id"),
            external_ticket_id=state.get("external_ticket_id"),
            external_thread_id=state.get("external_thread_id"),
            source_meta=source_meta,
        )

        # Claim the single send before calling the channel so a retry cannot send twice.
        db_ready = db_pool.pool is not None
        if ticket_id and tenant_id and db_ready:
            existing_claim = await get_ticket_send_claim(ticket_id, tenant_id)
            if existing_claim and existing_claim.get("status") in {"sent", "no_send"}:
                logger.info("Send claim already finalized; skipping send | ticket_id=%s", ticket_id)
                return {"auto_send_reason": "Reply was already sent."}
            if existing_claim is None and await ticket_exists_by_id(ticket_id, tenant_id):
                claimed = await try_claim_ticket_send(
                    ticket_id=ticket_id,
                    tenant_id=tenant_id,
                    status="claimed",
                    final_message=reply_text,
                    final_hash=message_fingerprint(reply_text),
                    claimed_by="auto_send",
                )
                if not claimed:
                    return {"auto_send_reason": "Reply was already claimed; skipping send."}

        adapter = get_adapter(source, tenant_id)
        try:
            message_id = await adapter.send_reply(ticket, reply_text)
        except Exception as exc:
            if ticket_id and tenant_id and db_ready and await ticket_exists_by_id(ticket_id, tenant_id):
                await mark_ticket_send_failed(ticket_id, tenant_id, f"{type(exc).__name__}: {exc}")
            raise

        if ticket_id and message_id:
            await log_outbound_send(ticket_id=ticket_id, source=source, message_id=message_id)
            if tenant_id and db_ready and await ticket_exists_by_id(ticket_id, tenant_id):
                await update_ticket_send_claim_status(ticket_id, tenant_id, "sent")
                await mark_ticket_send_recovered(ticket_id, tenant_id)
        logger.info("Auto-sent reply | ticket_id=%s source=%s message_id=%s", ticket_id, source, message_id)

    return {
        "auto_send_reason": "Auto sending the ticket. Because the decision is auto_send"
    }
