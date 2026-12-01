import logging

from graph.state.state import AgentState
from integrations.registry import ADAPTER_REGISTRY, get_adapter

logger = logging.getLogger(__name__)


def _format_review_notification(state: AgentState, reasons: list[str]) -> str:
    decision = state.get("gate_decision") or {}
    issues = state.get("issues") or []
    drafts = state.get("draft_results") or []

    summary_lines = [f"- [{i.get('category')}] {i.get('summary')}" for i in issues] or ["- (no summary)"]
    draft_lines = [
        (d.get("draft_text") or "").strip() or f"(no draft: {d.get('grounding_status')})"
        for d in drafts
    ] or ["(no drafts)"]

    score = decision.get("ticket_score")
    threshold = decision.get("threshold")
    score_str = f"{score:.4f} (threshold {threshold})" if isinstance(score, (int, float)) else f"N/A (threshold {threshold})"

    return (
        f"Ticket held for human review (source={state.get('source')}, ticket_id={state.get('ticket_id')})\n"
        f"Summary:\n" + "\n".join(summary_lines) + "\n\n"
        f"Draft:\n" + "\n\n".join(draft_lines) + "\n\n"
        f"Confidence score: {score_str}\n"
        f"Reasons: {'; '.join(reasons)}"
    )


async def human_review_node(state: AgentState):
    decision = state.get("gate_decision") or {}
    reasons = decision.get("reasons") or ["no gate decision was recorded"]

    source = state.get("source")
    tenant_id = state.get("tenant_id")
    if source and source in ADAPTER_REGISTRY and tenant_id:
        adapter = get_adapter(source, tenant_id)
        message = _format_review_notification(state, reasons)
        try:
            await adapter.notify(message)
        except NotImplementedError:
            pass
        except Exception:
            logger.exception("Failed to send human review notification | source=%s ticket_id=%s", source, state.get("ticket_id"))

    return {
        "human_review_reason": "Waiting for human review: " + "; ".join(reasons)
    }
