from config.tenant_config import get_tenant_config
from graph.inbound_safety import MAX_TICKET_TEXT
from tools.database.inbound_safety import admit_ticket


async def inbound_admission_node(state):
    config = await get_tenant_config(state["tenant_id"])
    ticket_id, safety, proceed = await admit_ticket(state, config)
    update = {
        "ticket_id": ticket_id,
        "intake_safety": safety,
        "intake_proceed": proceed,
        "tenant_config": config.model_dump(),
    }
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
    return "triage" if state["intake_proceed"] else "stop"
