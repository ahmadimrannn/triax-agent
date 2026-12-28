from config.tenant_config import get_tenant_config
from graph.conversation_context import bound_recent_messages
from graph.inbound_safety import MAX_TICKET_TEXT
from tools.database.conversations import admit_delivery, load_continuation, load_recent_messages
from tools.database.inbound_safety import admit_ticket


async def inbound_admission_node(state):
    config = await get_tenant_config(state["tenant_id"])
    turn_id = revision = None
    if state.get("conversation_delivery"):
        ticket_id, safety, turn_id, revision, proceed = await admit_delivery(state, config)
    else:
        ticket_id, safety, proceed = await admit_ticket(state, config)
    update = {
        "ticket_id": ticket_id,
        "intake_safety": safety,
        "intake_proceed": proceed,
        "tenant_config": config.model_dump(),
        "turn_id": turn_id,
        "turn_revision": revision,
        "human_review_reason": "",
        "commerce": {},
        "order_prompt_allowed": False,
        "crm_contact": {},
    }
    if proceed and turn_id:
        history = await load_recent_messages(ticket_id, state["tenant_id"], turn_id, revision)
        update["recent_messages"] = bound_recent_messages(history)
        continuation = await load_continuation(ticket_id, state["tenant_id"], turn_id, revision)
        if continuation:
            update.update(continuation)
        else:
            update["intake_proceed"] = False
    if not proceed:
        update["gate_decision"] = {
            "route": "human_review",
            "reasons": safety["reasons"] or ["duplicate_delivery"],
            "ticket_score": None,
            "threshold": config.auto_send_max_distance,
            "draft_hash": "",
        }
        update["ticket_text"] = state["ticket_text"][:MAX_TICKET_TEXT]
    return update


def route_after_admission(state):
    if not state["intake_proceed"] and (state.get("intake_safety") or {}).get("disposition") == "manual_review":
        return "manual_identity"
    return "triage" if state["intake_proceed"] else "stop"
