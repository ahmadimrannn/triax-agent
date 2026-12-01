import logging

from config.langfuse_config.handler import langfuse
from graph.gate import gate_node
from graph.state.state import AgentState

logger = logging.getLogger(__name__)


async def confidence_gate_node(state: AgentState):
    result = gate_node(state)
    decision = result["gate_decision"]

    try:
        langfuse.update_current_trace(
            metadata={
                "tenant_id": str(state.get("tenant_id", "")),
                "ticket_id": str(state.get("ticket_id", "")),
                "gate_route": decision.get("route"),
                "ticket_score": decision.get("ticket_score"),
                "threshold": decision.get("threshold"),
                "gate_reasons": decision.get("reasons"),
            }
        )
    except Exception:
        logger.debug("Langfuse trace update skipped for confidence_gate", exc_info=True)

    return result
