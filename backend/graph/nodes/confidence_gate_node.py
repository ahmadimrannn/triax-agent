import logging

from config.langfuse_config.handler import langfuse
from graph.gate import gate_node
from graph.state.state import AgentState
from tools.database.proposals import mark_proposals_would_auto_send
from tools.database.inbound_safety import record_safety_hold
from tools.database.conversations import record_turn_hold

logger = logging.getLogger(__name__)


async def confidence_gate_node(state: AgentState):
    result = gate_node(state)
    decision = result["gate_decision"]
    language_reasons = list(state.get("language_safety_flags") or [])
    if state.get("language_unsure"):
        language_reasons.append("language_unsure")
    elif state.get("language") not in (state.get("tenant_config") or {}).get("enabled_languages", ["en"]):
        language_reasons.append("language_not_enabled")
    elif state.get("language") != "en":
        language_reasons.append("non_english_review_only")
    if language_reasons:
        decision = {**decision, "route": "human_review",
                    "reasons": [*decision.get("reasons", []), *language_reasons]}
        result = {"gate_decision": decision}
    if state.get("pending_question") and not state.get("answers_pending_question"):
        decision = {
            **decision, "route": "human_review", "reasons": [*decision.get("reasons", []), "clarification_not_answered"],
        }
        result = {"gate_decision": decision}
    if state.get("clarification_field") and decision.get("route") != "human_review":
        decision = {
            **decision, "route": "human_review", "reasons": [*decision.get("reasons", []), "clarification_requires_review"],
        }
        result = {"gate_decision": decision}
    would_auto_send = decision.get("route") == "auto_send"

    tenant_id = state.get("tenant_id")
    ticket_id = state.get("ticket_id")
    if tenant_id and ticket_id:
        try:
            scope = {"turn_id": state["turn_id"], "turn_revision": state["turn_revision"]} if state.get("turn_id") else {}
            await mark_proposals_would_auto_send(ticket_id, tenant_id, would_auto_send, **scope)
        except Exception:
            logger.debug("Skipped persisting would_auto_send", exc_info=True)
        if state.get("intake_proceed") and decision.get("route") == "human_review":
            checks = {
                "unsafe_internal_disclosure": "unsafe_internal_disclosure",
                "unsafe_customer_identifier": "unsafe_customer_identifier",
                "angry customer sentiment": "negative_sentiment",
                "prompt injection pattern": "instruction_like_input",
                "escalation keyword": "escalation_keyword",
                "VIP sender": "vip_sender",
            }
            reasons = [code for text, code in checks.items() if any(text in reason for reason in decision["reasons"])]
            if reasons:
                if state.get("turn_id"):
                    await record_turn_hold(state, reasons)
                else:
                    await record_safety_hold(ticket_id, tenant_id, reasons)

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
