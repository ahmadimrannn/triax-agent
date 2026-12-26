import json
import logging
import os
from typing import Literal

from langgraph.graph import END
from langgraph.types import Command, interrupt

from graph.assembler import assemble_ticket_reply, customer_name, retrieved_evidence
from graph.gate import GateBypassError
from graph.state.state import AgentState
from integrations.registry import ADAPTER_REGISTRY, get_adapter
from integrations.slack.adapter import SlackAdapter
from tools.database.conversations import approval_ref, publish_turn_review
from tools.database.slack import get_slack_integration_by_id, upsert_slack_review_message
from utils.approval_tokens import create_approval_token

logger = logging.getLogger(__name__)


def _format_review_notification(state: AgentState, reasons: list[str]) -> str:
    decision = state.get("gate_decision") or {}
    issues = state.get("issues") or []
    drafts = state.get("draft_results") or []

    summary_lines = [f"- [{i.get('category')}] {i.get('summary')}" for i in issues] or ["- (no summary)"]
    # Build draft lines and use a pending label only when text is missing.
    draft_lines = [
        (d.get("draft_text") or "").strip() or "Draft pending."
        for d in drafts
    ] or ["Draft pending."]

    score = decision.get("ticket_score")
    threshold = decision.get("threshold")
    score_str = f"{score:.4f} (threshold {threshold})" if isinstance(score, (int, float)) else f"N/A (threshold {threshold})"

    ticket_id = state.get("ticket_id")
    draft_hash = decision.get("draft_hash") or ""
    source = state.get("source")

    plain = (
        f"Ticket held for human review (source={source}, ticket_id={ticket_id})\n"
        f"Summary:\n" + "\n".join(summary_lines) + "\n\n"
        f"Draft:\n" + "\n\n".join(draft_lines) + "\n\n"
        f"Confidence score: {score_str}\n"
        f"Reasons: {'; '.join(reasons)}"
    )

    if ticket_id and os.getenv("APPROVAL_HMAC_SECRET", os.getenv("CREDENTIALS_ENCRYPTION_KEY", "")):
        base_url = os.getenv("APP_BASE_URL", "http://localhost:8000").rstrip("/")
        tenant_id_str = str(state.get("tenant_id") or "")
        ref = approval_ref(state.get("turn_id"), state.get("turn_revision"))
        approve_tok = create_approval_token(ticket_id, "approve", draft_hash, tenant_id=tenant_id_str, review_ref=ref)
        reject_tok = create_approval_token(ticket_id, "reject", draft_hash, tenant_id=tenant_id_str, review_ref=ref)
        plain += (
            f"\n\nApprove: {base_url}/approvals/decide?token={approve_tok}"
            f"\nReject:  {base_url}/approvals/decide?token={reject_tok}"
        )

    if source == "slack" and ticket_id:
        return json.dumps({
            "_slack_review": True,
            "ticket_id": str(ticket_id),
            "thread_id": state.get("thread_id", ""),
            "draft_hash": draft_hash,
            "fallback_text": plain,
            "markdown_text": (
                f"*Ticket held for human review* (`{ticket_id}`)\n"
                f"*Summary:*\n" + "\n".join(summary_lines) + "\n\n"
                f"*Draft:*\n" + "\n\n".join(draft_lines) + "\n\n"
                f"*Confidence score:* {score_str}\n"
                f"*Reasons:* {'; '.join(reasons)}"
            ),
        })

    return plain


async def _post_slack_review_if_configured(state: AgentState, tenant_id, ticket_id) -> None:
    """Post the Slack review message to the tenant's review channel only (never the source channel)."""
    integration_id = state.get("source_integration_id")
    if not integration_id or not ticket_id:
        return
    integration = await get_slack_integration_by_id(integration_id)
    if not integration or integration.get("status") != "active" or integration.get("tenant_id") != tenant_id:
        return
    review_channel_id = (integration.get("metadata") or {}).get("review_channel_id")
    if not review_channel_id:
        logger.info("No Slack review channel configured; leaving ticket in dashboard | ticket_id=%s", ticket_id)
        return

    adapter = SlackAdapter(tenant_id=tenant_id, integration_id=integration_id)
    try:
        result = await adapter.post_review_request(state, str(review_channel_id))
    except NotImplementedError:
        return
    except Exception:
        logger.exception(
            "Failed to post Slack review message; ticket stays in dashboard | ticket_id=%s", ticket_id
        )
        return

    message_ts = (result or {}).get("message_ts")
    if not message_ts:
        return
    await upsert_slack_review_message(
        ticket_id=ticket_id,
        tenant_id=tenant_id,
        integration_id=integration_id,
        channel_id=(result or {}).get("channel_id") or str(review_channel_id),
        message_ts=str(message_ts),
    )


async def human_review_node(state: AgentState) -> Command[Literal["auto_send", "__end__"]]:
    decision = state.get("gate_decision") or {}
    reasons = decision.get("reasons") or ["no gate decision was recorded"]
    ticket_id = state.get("ticket_id")
    draft_hash = decision.get("draft_hash") or ""

    source = state.get("source")
    tenant_id = state.get("tenant_id")
    published = await publish_turn_review(state, draft_hash) if state.get("turn_id") else "new"
    if published == "stale":
        return Command(goto=END, update={"human_review_reason": "Draft was superseded."})
    if published == "new" and source == "slack":
        if tenant_id and ticket_id:
            await _post_slack_review_if_configured(state, tenant_id, ticket_id)
    elif published == "new" and source and source in ADAPTER_REGISTRY and tenant_id:
        adapter = get_adapter(source, tenant_id)
        message = _format_review_notification(state, reasons)
        try:
            await adapter.notify(message)
        except NotImplementedError:
            pass
        except Exception:
            logger.exception("Failed to send human review notification | source=%s ticket_id=%s", source, ticket_id)

    resume_payload = interrupt(
        {
            "ticket_id": str(ticket_id) if ticket_id else "",
            "draft_hash": draft_hash,
            "reasons": reasons,
        }
    )

    action = (resume_payload or {}).get("action") if isinstance(resume_payload, dict) else None
    reviewer = (resume_payload or {}).get("reviewer", "unknown") if isinstance(resume_payload, dict) else "unknown"
    edited_text = (resume_payload or {}).get("edited_text") if isinstance(resume_payload, dict) else None

    if isinstance(resume_payload, dict) and "final_message" in resume_payload:
        final_msg = resume_payload.get("final_message")
        if not final_msg:
            return Command(
                goto=END,
                update={
                    "human_review_reason": f"Rejected by {reviewer}: " + "; ".join(reasons),
                },
            )
        violations = []
        fingerprints = []
        assemble_ticket_reply([], {}, {}, state.get("tenant_config"), language=state.get("language"),
                              violations=violations, preassembled_reply=final_msg, fingerprints=fingerprints,
                              evidence=retrieved_evidence(state), name=customer_name(state.get("sender")))
        if violations:
            return Command(goto=END, update={"human_review_reason": "; ".join(violations)})
        final_hash = fingerprints[0]
        expected_hash = resume_payload.get("final_hash")
        if expected_hash and expected_hash != final_hash:
            raise GateBypassError("Final assembled message hash mismatch.")
        approved_decision = {
            **decision,
            "route": "auto_send",
            "reasons": [],
            "draft_hash": final_hash,
        }
        return Command(
            goto="auto_send",
            update={
                "final_reply_text": final_msg,
                "final_ticket_status": resume_payload.get("ticket_status"),
                "gate_decision": approved_decision,
                "human_review_reason": f"Approved by {reviewer}",
            },
        )

    if action == "approve":
        updated_drafts = list(state.get("draft_results") or [])
        if isinstance(edited_text, str) and edited_text.strip():
            clean_edit = edited_text.strip()
            if updated_drafts:
                updated_drafts = [{**updated_drafts[0], "draft_text": clean_edit}] + [
                    {**d, "draft_text": ""} for d in updated_drafts[1:]
                ]
            else:
                updated_drafts = [{"issue_id": "0", "draft_text": clean_edit}]
        issues = state.get("issues") or []
        proposals = {str(d["issue_id"]): d for d in updated_drafts}
        decisions = {str(i): {"decision": "approved"} for i in range(len(issues))}
        violations = []
        fingerprints = []
        final_msg, target = assemble_ticket_reply(issues, proposals, decisions, state.get("tenant_config"),
                                                  language=state.get("language"), violations=violations,
                                                  fingerprints=fingerprints, evidence=retrieved_evidence(state),
                                                  name=customer_name(state.get("sender")))
        if violations or not fingerprints:
            return Command(goto=END, update={"human_review_reason": "; ".join(dict.fromkeys(violations))})
        final_hash = fingerprints[0]

        approved_decision = {
            **decision,
            "route": "auto_send",
            "reasons": [],
            "draft_hash": final_hash,
        }
        return Command(
            goto="auto_send",
            update={
                "draft_results": updated_drafts,
                "final_reply_text": final_msg,
                "final_ticket_status": target,
                "gate_decision": approved_decision,
                "human_review_reason": f"Approved by {reviewer}",
            },
        )

    return Command(
        goto=END,
        update={
            "human_review_reason": f"Rejected by {reviewer}: " + "; ".join(reasons),
        },
    )
