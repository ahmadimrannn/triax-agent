import logging
import uuid
from typing import Any
from uuid import UUID

from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from config.langfuse_config.handler import langfuse_handler
from integrations.base import NormalizedTicket

logger = logging.getLogger(__name__)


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
    ticket_meta: dict[str, Any] | None = None,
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
        "ticket_meta": ticket_meta or {},

        "ticket_id": "",
        "tenant_name": "",
        "issues": [],
        
        "retrieved_results": {},
        "draft_results": [],

        "gate_decision": {}
    }

    config = {
        "configurable": {
            "thread_id": active_thread_id,
        },
        "callbacks": [langfuse_handler],
        "metadata": {
            "langfuse_tags": [f"tenant:{tenant_id}", f"source:{source or 'api'}"],
            "tenant_id": str(tenant_id),
            "source": source or "api",
        },
    }

    final_state: dict[str, Any] = {}

    try:
        async for state_snapshot in graph.astream(
            initial_state,
            config,
            stream_mode="values",
        ):
            ticket_id = state_snapshot.get("ticket_id")
            issues = state_snapshot.get("issues")

            logger.info(
                "Graph state | "
                "tenant_id=%s ticket_id=%s issues=%s",
                tenant_id,
                ticket_id,
                issues,
            )

            final_state = state_snapshot

    except Exception:
        logger.exception(
            "Graph execution failed | thread_id=%s tenant_id=%s",
            active_thread_id,
            tenant_id,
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
        ticket_meta=ticket.metadata,
    )


async def resume_graph(
    graph: CompiledStateGraph,
    thread_id: str,
    action: str,
    reviewer: str,
) -> dict[str, Any]:
    """Resume a paused HITL graph checkpoint via Command(resume=...)."""
    config = {
        "configurable": {"thread_id": thread_id},
        "callbacks": [langfuse_handler],
    }
    final_state: dict[str, Any] = {}
    async for state_snapshot in graph.astream(
        Command(resume={"action": action, "reviewer": reviewer}),
        config,
        stream_mode="values",
    ):
        final_state = state_snapshot
    return final_state