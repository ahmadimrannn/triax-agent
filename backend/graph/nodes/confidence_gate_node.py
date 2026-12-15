import logging

from config.langfuse_config.handler import langfuse
from graph.gate import gate_node
from graph.state.state import AgentState
from tools.database.proposals import mark_proposals_would_auto_send

logger = logging.getLogger(__name__)


async def confidence_gate_node(state: AgentState):
    result = gate_node(state)
    decision = result["gate_decision"]
    would_auto_send = decision.get("route") == "auto_send"

    tenant_id = state.get("tenant_id")
    ticket_id = state.get("ticket_id")
    if tenant_id and ticket_id:
        try:
            await mark_proposals_would_auto_send(ticket_id, tenant_id, would_auto_send)
        except Exception:
            logger.debug("Skipped persisting would_auto_send", exc_info=True)

    mode = (state.get("tenant_config") or {}).get("mode", "auto")
    if mode == "assist" and decision.get("route") == "auto_send":
        decision = {
            **decision,
            "route": "human_review",
            "reasons": list(decision.get("reasons") or []) + ["assist mode: human review required"],
        }
        result = {"gate_decision": decision}

    try:
        langfuse.update_current_trace(
            metadata={
                "tenant_id": str(state.get("tenant_id", "")),
                "ticket_id": str(state.get("ticket_id", "")),
                "gate_route": decision.get("route"),
                "would_auto_send": would_auto_send,
                "mode": mode,
                "ticket_score": decision.get("ticket_score"),
                "threshold": decision.get("threshold"),
                "gate_reasons": decision.get("reasons"),
            }
        )
    except Exception:
        logger.debug("Langfuse trace update skipped for confidence_gate", exc_info=True)

    return result
