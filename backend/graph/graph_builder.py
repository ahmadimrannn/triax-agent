from langgraph.graph import StateGraph, START, END

from graph.state.state import AgentState
from graph.nodes.triage_agent_node import triage_agent_node
from graph.nodes.retrieval_node import retrieval_node
from graph.nodes.draft_agent_node import draft_agent_node
from graph.nodes.confidence_gate_node import confidence_gate_node
from graph.nodes.auto_send import auto_send_node
from graph.nodes.human_review import human_review_node
from graph.nodes.inbound_admission import inbound_admission_node, route_after_admission
from graph.nodes.identity_node import identity_node
from graph.nodes.context_node import context_node
from graph.nodes.provider_context_node import provider_context_node, manual_crm_context_node
from graph.nodes.procedure_node import procedure_node
from graph.nodes.action_wait import action_wait_node

from graph.router.router import route_after_gate
from tools import db_pool


def build_graph(*, context_override=None, provider_context_override=None, manual_crm_context_override=None):
    if db_pool.checkpointer is None:
        raise RuntimeError(
            "LangGraph checkpointer has not been initialized."
        )

    builder = StateGraph(AgentState)

    builder.add_node("inbound_admission", inbound_admission_node)
    builder.add_node("identity", identity_node)
    builder.add_node("context", context_override or context_node)
    builder.add_node("manual_identity", identity_node)
    builder.add_node("manual_crm_context", manual_crm_context_override or manual_crm_context_node)
    builder.add_node("triage_agent", triage_agent_node)
    builder.add_node("provider_context", provider_context_override or provider_context_node)
    builder.add_node("procedure", procedure_node)
    builder.add_node("action_wait", action_wait_node)
    builder.add_node("retrieval_node", retrieval_node)
    builder.add_node("draft_agent", draft_agent_node)
    builder.add_node("confidence_gate", confidence_gate_node)
    builder.add_node("auto_send", auto_send_node)
    builder.add_node("human_review", human_review_node)

    builder.add_edge(START, "inbound_admission")
    builder.add_conditional_edges(
        "inbound_admission", route_after_admission, {"triage": "identity", "manual_identity": "manual_identity", "stop": END}
    )
    builder.add_edge("identity", "triage_agent")
    builder.add_edge("manual_identity", "manual_crm_context")
    builder.add_edge("manual_crm_context", END)
    builder.add_edge("triage_agent", "retrieval_node")
    builder.add_edge("retrieval_node", "context")
    builder.add_edge("context", "provider_context")
    builder.add_edge("provider_context", "procedure")
    builder.add_conditional_edges("procedure", _after_procedure, {"wait": "action_wait", "draft": "draft_agent"})
    builder.add_edge("action_wait", "draft_agent")
    builder.add_edge("draft_agent", "confidence_gate")
    builder.add_conditional_edges(
        "confidence_gate",
        route_after_gate,
        {
            "auto_send": "auto_send",
            "human_review": "human_review"
        }
    )
    builder.add_conditional_edges("auto_send", _after_auto_send, {"wait": "action_wait", "end": END})

    return builder.compile(
        checkpointer=db_pool.checkpointer,
    )


def _has_waiting_actions(state):
    return any(result.get("status") == "waiting_approval" for result in (state.get("procedure_results") or {}).values())


def _after_procedure(state):
    return "wait" if _has_waiting_actions(state) and not (state.get("tenant_config") or {}).get("action_holding_message_enabled", True) else "draft"


def _after_auto_send(state):
    return "wait" if state.get("outbound_sent") and _has_waiting_actions(state) else "end"
