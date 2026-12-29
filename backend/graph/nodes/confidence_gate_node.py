import logging

from config.langfuse_config.handler import langfuse
from graph.gate import gate_node
from graph.assembler import assemble_ticket_reply, customer_name, retrieved_evidence
from graph.language import latin_language_conflict, non_english_send_hold, server_error_hold, trial_billing_hold
from graph.state.state import AgentState
from tools.database.proposals import mark_proposals_would_auto_send
from tools.database.inbound_safety import record_safety_hold
from tools.database.conversations import record_turn_hold

logger = logging.getLogger(__name__)


async def confidence_gate_node(state: AgentState):
    language = state.get("language")
    style_reasons = []
    fingerprints = []
    assembled = None
    drafts = state.get("draft_results") or []
    issues = state.get("issues") or []
    if language and drafts and issues:
        proposals = {str(d["issue_id"]): d for d in drafts}
        decisions = {str(i): {"decision": "approved"} for i in range(len(issues))}
        assembled, _ = assemble_ticket_reply(issues, proposals, decisions, state.get("tenant_config"),
                                             language=language, violations=style_reasons, fingerprints=fingerprints,
                                             evidence=retrieved_evidence(state), name=customer_name(state.get("sender")))
    commerce_local = state.get("commerce") or {}
    if commerce_local:
        try:
            from connectors.order_snapshot import load_order_snapshot
            orders = await load_order_snapshot(state)
            commerce_local = {**commerce_local, "order": orders[0].model_dump(mode="json")} if len(orders) == 1 else {}
        except Exception:
            commerce_local = {}
    result = gate_node({**state, "commerce": commerce_local})
    decision = result["gate_decision"]
    connector_reasons = list(state.get("connector_holds") or [])
    # A confirmed VIP or an indeterminate connected CRM requires review.
    crm_vip = state.get("crm_vip")
    if (isinstance(crm_vip, dict) and crm_vip.get("connected") and crm_vip.get("status") != "no"
            and "vip_requires_review" not in decision.get("reasons", [])):
        connector_reasons.append("vip_requires_review")
    commerce_draft = bool(len(drafts) == 1 and drafts[0].get("grounding_type") == "connector_data" and state.get("commerce"))
    generic_connector_data = set((state.get("connector_context") or {}).keys()) - {"orders", "crm"}
    if state.get("connector_context") and (not commerce_draft or generic_connector_data):
        connector_reasons.append("connector_facts_require_review")
    if commerce_draft:
        try:
            from connectors.orders import Order
            from connectors.commerce_rules import draft_facts_supported
            order = Order.model_validate(commerce_local["order"])
            if not assembled or not draft_facts_supported(assembled, order):
                connector_reasons.append("connector_facts_unverified")
        except Exception:
            connector_reasons.append("connector_facts_unverified")
    if connector_reasons:
        decision = {**decision, "route": "human_review", "reasons": [*decision.get("reasons", []), *connector_reasons]}
        result = {"gate_decision": decision}
    if state.get("identity_level") != "verified":
        decision = {**decision, "route": "human_review", "reasons": [*decision.get("reasons", []), "identity_unverified"]}
        result = {"gate_decision": decision}
    if ((state.get("safety_context") or {}).get("identity_facts") or {}).get("proof_source") == "webhook_signed":
        decision = {**decision, "route": "human_review", "reasons": [*decision.get("reasons", []), "webhook_reply_not_configured"]}
        result = {"gate_decision": decision}
    language_reasons = [*(state.get("language_safety_flags") or []), *style_reasons]
    if trial_billing_hold(state.get("message_body") or state.get("ticket_text") or "", state.get("tenant_config") or {}):
        language_reasons.append("trial_billing_review")
    if server_error_hold(state.get("message_body") or state.get("ticket_text") or ""):
        language_reasons.append("server_error_review")
    if latin_language_conflict(state.get("message_body") or state.get("ticket_text") or "", language):
        language_reasons.append("language_unsure")
    if state.get("language_unsure") or language not in {"en", "es", "hi", "ur", "roman_ur"}:
        language_reasons.append("language_unsure")
    elif state.get("language") not in (state.get("tenant_config") or {}).get("enabled_languages", ["en"]):
        language_reasons.append("language_not_enabled")
    if non_english_send_hold(state.get("message_body") or state.get("ticket_text") or "", language,
                             state.get("tenant_config") or {}):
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

    if decision.get("route") == "auto_send" and assembled:
        decision = {**decision, "draft_hash": fingerprints[0]}
        result = {"gate_decision": decision, "final_reply_text": assembled}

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
