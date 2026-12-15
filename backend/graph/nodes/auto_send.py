import logging

from graph.gate import verify_approval
from graph.state.state import AgentState
from integrations.base import NormalizedTicket
from integrations.registry import ADAPTER_REGISTRY, get_adapter
from tools.database.outbound_log import log_outbound_send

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
        adapter = get_adapter(source, tenant_id)
        ticket = NormalizedTicket(
            tenant_id=tenant_id,
            source=source,
            external_id=state["external_id"],
            thread_ref=state.get("thread_ref"),
            sender=state.get("sender") or "unknown",
            subject=state.get("subject") or "",
            body=state.get("ticket_text") or "",
            has_attachments=bool(state.get("has_attachments")),
            metadata=state.get("ticket_meta") or {},
        )
        message_id = await adapter.send_reply(ticket, reply_text)
        if ticket_id and message_id:
            await log_outbound_send(ticket_id=ticket_id, source=source, message_id=message_id)
        logger.info("Auto-sent reply | ticket_id=%s source=%s message_id=%s", ticket_id, source, message_id)

    return {
        "auto_send_reason": "Auto sending the ticket. Because the decision is auto_send"
    }
