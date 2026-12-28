import logging
import uuid
from typing import Any
from uuid import UUID

from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from config.langfuse_config.handler import langfuse_handler
from integrations.base import NormalizedTicket
from integrations.auth_failure import OutboundAuthenticationFailure
from tools import db_pool
from tools.database.conversations import fail_turn
from tools.database.ticket_actions import mark_ticket_failed
from utils.safety import redact_pii

logger = logging.getLogger(__name__)


async def _safe_trace_callbacks(tenant_id):
    """Do not export provider facts until trace masking is proven end to end."""
    if not tenant_id or db_pool.pool is None:
        return []
    try:
        connected = await db_pool.fetch_one("""SELECT 1 FROM connector_configs WHERE tenant_id = %s AND enabled
            AND kind IN ('shopify', 'stripe', 'hubspot', 'ship24') LIMIT 1""", (tenant_id,))
        return [] if connected else [langfuse_handler]
    except Exception:
        return []


async def _resume_trace_callbacks(thread_id):
    # A saved checkpoint can contain earlier provider-informed drafts even if
    # the provider was disabled after the checkpoint was created.
    return []



async def execute_graph(
    graph: CompiledStateGraph,
    ticket_text: str,
    tenant_id: UUID,
    thread_id: str | None = None,
    source: str | None = None,
    external_id: str | None = None,
    thread_ref: str | None = None,
    sender: str | None = None,
    subject: str | None = None,
    has_attachments: bool = False,
    ticket_meta: dict[str, Any] | None = None,
    source_integration_id: UUID | None = None,
    source_resource_id: UUID | None = None,
    external_ticket_id: str | None = None,
    external_thread_id: str | None = None,
    source_meta: dict[str, Any] | None = None,
    safety_context: dict[str, Any] | None = None,
    delivery: NormalizedTicket | None = None,
) -> dict[str, Any]:

    active_thread_id = thread_id or str(uuid.uuid4())

    initial_state = {
        "tenant_id": tenant_id,
        "ticket_text": ticket_text,
        "thread_id": active_thread_id,
        "source": source,
        "external_id": external_id,
        "thread_ref": thread_ref,
        "sender": sender,
        "subject": subject,
        "has_attachments": has_attachments,
        "language": "en",
        "ticket_meta": ticket_meta or {},
        "source_integration_id": source_integration_id,
        "source_resource_id": source_resource_id,
        "external_ticket_id": external_ticket_id,
        "external_thread_id": external_thread_id,
        "source_meta": source_meta or {},
        "safety_context": safety_context or {},

        "ticket_id": "",
        "tenant_name": "",
        "issues": [],
        
        "retrieved_results": {},
        "draft_results": [],

        "gate_decision": {}
    }
    if delivery:
        initial_state.update(
            conversation_delivery=True,
            message_body=delivery.body,
            sender_role=delivery.sender_role,
            message_direction=delivery.message_direction,
            provider_message_id=delivery.provider_message_id,
            provider_timestamp=delivery.provider_timestamp,
        )

    trace_callbacks = await _safe_trace_callbacks(tenant_id)
    initial_state["provider_context_allowed"] = not bool(trace_callbacks)
    config = {
        "configurable": {
            "thread_id": active_thread_id,
        },
        "callbacks": trace_callbacks,
        "metadata": {
            "langfuse_tags": [f"tenant:{tenant_id}", f"source:{source or 'api'}"],
            "tenant_id": str(tenant_id),
            "source": source or "api",
        },
    }

    final_state: dict[str, Any] = {}
    last_ticket_id: str = ""
    failed_node: str = "triage_agent"

    try:
        async for state_snapshot in graph.astream(
            initial_state,
            config,
            stream_mode="values",
        ):
            ticket_id = state_snapshot.get("ticket_id")
            if ticket_id:
                last_ticket_id = str(ticket_id)
            issues = state_snapshot.get("issues")
            if state_snapshot.get("gate_decision"):
                failed_node = "auto_send_or_human_review"
            elif state_snapshot.get("draft_results"):
                failed_node = "confidence_gate"
            elif state_snapshot.get("retrieved_results"):
                failed_node = "draft_agent"
            elif issues:
                failed_node = "retrieval_node"

            logger.info(
                "Graph state | "
                "tenant_id=%s ticket_id=%s issues=%s",
                tenant_id,
                ticket_id,
                redact_pii(str(issues)),
            )

            final_state = state_snapshot

    except Exception as exc:
        try:
            setattr(exc, "_triax_ticket_id", last_ticket_id)
            setattr(exc, "_triax_failed_node", failed_node)
        except Exception:
            pass
        if last_ticket_id and not isinstance(exc, OutboundAuthenticationFailure):
            try:
                error = f"{type(exc).__name__}: {exc}"
                if final_state.get("turn_id"):
                    await fail_turn(UUID(last_ticket_id), tenant_id, final_state["turn_id"],
                                    final_state["turn_revision"], error)
                else:
                    await mark_ticket_failed(UUID(last_ticket_id), tenant_id, error)
            except Exception:
                logger.debug("Failed to mark ticket %s as failed", last_ticket_id, exc_info=True)
        logger.exception(
            "Graph execution failed | thread_id=%s tenant_id=%s ticket_id=%s failed_node=%s",
            active_thread_id,
            tenant_id,
            last_ticket_id or "unknown",
            failed_node,
        )
        raise

    return final_state


async def execute_normalized_ticket(
    graph: CompiledStateGraph,
    ticket: NormalizedTicket,
    thread_id: str | None = None,
) -> dict[str, Any]:
    """Run the existing pipeline on a NormalizedTicket from any ChannelAdapter."""
    ticket_text = (
        f"Subject: {ticket.subject}\n\n{ticket.body}"
        if ticket.subject.strip()
        else ticket.body
    )
    return await execute_graph(
        graph=graph,
        ticket_text=ticket_text,
        tenant_id=ticket.tenant_id,
        thread_id=thread_id,
        source=ticket.source,
        external_id=ticket.external_id,
        thread_ref=ticket.thread_ref,
        sender=ticket.sender,
        subject=ticket.subject,
        has_attachments=ticket.has_attachments,
        ticket_meta=ticket.metadata,
        source_integration_id=ticket.source_integration_id,
        source_resource_id=ticket.source_resource_id,
        external_ticket_id=ticket.external_ticket_id,
        external_thread_id=ticket.external_thread_id,
        source_meta=ticket.source_meta,
        safety_context=ticket.safety_context,
        delivery=ticket if (
            (ticket.source == "gmail" and ticket.safety_context.get("account"))
            or (ticket.source == "slack" and ticket.source_integration_id)
            or ticket.source in {"email_forward", "webhook"}
        ) else None,
    )


async def resume_graph(
    graph: CompiledStateGraph,
    thread_id: str,
    action: str,
    reviewer: str,
    edited_text: str | None = None,
    final_message: str | None = None,
    final_hash: str | None = None,
    use_final_message: bool = False,
    ticket_status: str | None = None,
) -> dict[str, Any]:
    """Resume a paused HITL graph checkpoint via Command(resume=...)."""
    config = {
        "configurable": {"thread_id": thread_id},
        "callbacks": await _resume_trace_callbacks(thread_id),
    }
    payload: dict[str, Any] = {"action": action, "reviewer": reviewer}
    if edited_text is not None:
        payload["edited_text"] = edited_text
    if use_final_message:
        payload["final_message"] = final_message
        payload["final_hash"] = final_hash
        payload["ticket_status"] = ticket_status
    final_state: dict[str, Any] = {}
    async for state_snapshot in graph.astream(
        Command(resume=payload),
        config,
        stream_mode="values",
    ):
        final_state = state_snapshot
    return final_state
