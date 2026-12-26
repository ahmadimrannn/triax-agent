import logging
import uuid
from typing import Any
from uuid import UUID

from graph.assembler import assemble_ticket_reply
from graph.graph_executor import resume_graph
from graph.inbound_safety import unsafe_reply_reasons
from tools.db_pool import fetch_all, fetch_one
from tools.database.inbound_safety import record_safety_hold
from tools.database.conversations import (
    active_turn_review, approval_ref, begin_turn_review, end_turn_review, record_turn_review_decision, read_evidence_chunks,
)
from tools.database.jobs import enqueue_job
from tools.database.proposals import (
    finalize_ticket_send_state,
    get_issue_decisions,
    get_ticket_send_claim,
    get_ticket_thread_id,
    try_claim_ticket_send,
    upsert_issue_decision,
)
from tools.database.slack import get_slack_review_message
from config.tenant_config import get_tenant_config

logger = logging.getLogger(__name__)


class ReviewDecisionError(Exception):
    """Raised when a per-issue decision or finalize step is rejected."""

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


async def _pending_proposals(ticket_id: UUID, tenant_id: UUID) -> list[dict[str, Any]]:
    return await fetch_all(
        """
        SELECT p.issue_id, p.category, p.draft_text, p.grounding_status, p.reviewer_note, p.turn_id, p.turn_revision,
               p.retrieved_chunk_ids,
               ti.summary, ti.intent, ti.smalltalk_kind
        FROM active_ticket_proposals p
        LEFT JOIN (
            SELECT
                ti.ticket_id,
                COALESCE(ti.issue_id, (ROW_NUMBER() OVER (PARTITION BY ti.ticket_id ORDER BY ti.created_at, ti.id) - 1)::text) AS issue_id,
                ti.summary,
                ti.intent,
                ti.smalltalk_kind
            FROM active_ticket_issues ti
            JOIN tickets t2 ON t2.id = ti.ticket_id
            WHERE t2.tenant_id = %s
        ) ti ON ti.ticket_id = p.ticket_id AND ti.issue_id = p.issue_id
        WHERE p.ticket_id = %s AND p.tenant_id = %s AND p.status IN ('drafted', 'failed')
        ORDER BY p.issue_id ASC
        """,
        (tenant_id, ticket_id, tenant_id),
    )


async def _review_language(ticket_id: UUID, tenant_id: UUID) -> str:
    row = await fetch_one(
        """SELECT m.detected_language, m.language_confident FROM tickets t
           JOIN conversation_turns v ON v.id = t.active_turn_id AND v.ticket_id = t.id
           JOIN conversation_messages m ON m.id = v.trigger_message_id
                AND m.ticket_id = t.id AND m.tenant_id = t.tenant_id
           WHERE t.id = %s AND t.tenant_id = %s""", (ticket_id, tenant_id),
    )
    language = (row or {}).get("detected_language")
    if not row or not row.get("language_confident") or language not in {"en", "es", "hi", "ur", "roman_ur"}:
        raise ReviewDecisionError(422, "language_unsure")
    return language


async def get_ticket_review_context(ticket_id: UUID, tenant_id: UUID) -> dict[str, Any] | None:
    """Load ticket body, issues, proposals, decisions, and the Slack review message row."""
    ticket = await fetch_one(
        """
        SELECT id, tenant_id, body, body AS ticket_text, source, source_integration_id,
               external_ticket_id, external_thread_id, thread_id, sender, subject,
               source_meta, thread_ref, active_turn_id
        FROM tickets
        WHERE id = %s AND tenant_id = %s
        """,
        (ticket_id, tenant_id),
    )
    if not ticket:
        return None

    rows = await fetch_all(
        """
        SELECT p.issue_id, p.category, p.draft_text, p.grounding_status, p.status, p.turn_id, p.turn_revision,
               p.reviewer_note, p.decided_by, p.decision_note, ti.summary, ti.urgency,
               ti.intent, ti.smalltalk_kind
        FROM active_ticket_proposals p
        LEFT JOIN (
            SELECT
                ti.ticket_id,
                COALESCE(ti.issue_id, (ROW_NUMBER() OVER (PARTITION BY ti.ticket_id ORDER BY ti.created_at, ti.id) - 1)::text) AS issue_id,
                ti.summary,
                ti.urgency,
                ti.intent,
                ti.smalltalk_kind
            FROM active_ticket_issues ti
            JOIN tickets t2 ON t2.id = ti.ticket_id
            WHERE t2.tenant_id = %s
        ) ti ON ti.ticket_id = p.ticket_id AND ti.issue_id = p.issue_id
        WHERE p.ticket_id = %s AND p.tenant_id = %s
        ORDER BY p.issue_id ASC
        """,
        (tenant_id, ticket_id, tenant_id),
    )
    decisions = await get_issue_decisions(ticket_id, tenant_id)
    review_message = await get_slack_review_message(ticket_id, tenant_id)
    return {
        "ticket": ticket,
        "proposals": rows,
        "decisions": decisions,
        "review_message": review_message,
    }


async def submit_issue_decision(
    *,
    ticket_id: UUID,
    issue_id: str,
    tenant_id: UUID,
    action: str,
    decided_by: str,
    edited_text: str | None = None,
    reject_reason: str | None = None,
    review_ref: str | None = None,
) -> dict[str, Any]:
    """Record one per-issue approve/reject decision using the shared dashboard/Slack rules."""
    if action not in {"approve", "reject"}:
        raise ReviewDecisionError(400, "action must be 'approve' or 'reject'.")

    reason = (reject_reason or "").strip()
    if action == "reject" and not reason:
        raise ReviewDecisionError(422, "reject_reason is required when rejecting an issue.")

    claimed_row = await get_ticket_send_claim(ticket_id, tenant_id)
    if claimed_row:
        raise ReviewDecisionError(409, "Ticket decisions are locked after send.")

    proposals = await _pending_proposals(ticket_id, tenant_id)
    if not proposals:
        raise ReviewDecisionError(404, "Pending proposal not found for your tenant.")

    proposals_by_issue = {str(p["issue_id"]): p for p in proposals}
    target_issue = proposals_by_issue.get(str(issue_id))
    if not target_issue:
        raise ReviewDecisionError(404, f"Issue '{issue_id}' not found on ticket.")
    expected_ref = approval_ref(target_issue.get("turn_id"), target_issue.get("turn_revision"))
    if expected_ref != review_ref:
        raise ReviewDecisionError(409, "This draft was superseded. Refresh the ticket before reviewing.")

    if action == "approve":
        effective_text = (edited_text if edited_text is not None else target_issue.get("draft_text")) or ""
        if not effective_text.strip():
            raise ReviewDecisionError(
                422,
                "Cannot approve an empty draft. Edit the draft or reject the issue.",
            )
        if edited_text is not None:
            cfg = await get_tenant_config(tenant_id)
            language = await _review_language(ticket_id, tenant_id)
            evidence = await read_evidence_chunks(tenant_id, [chunk for p in proposals for chunk in p.get("retrieved_chunk_ids") or []])
            existing = await get_issue_decisions(ticket_id, tenant_id)
            preview_decisions = {
                str(p["issue_id"]): existing.get(str(p["issue_id"])) or {"decision": "approved"}
                for p in proposals
            }
            preview_decisions[str(issue_id)] = {"decision": "approved", "edited_text": edited_text}
            violations = []
            assembled, _ = assemble_ticket_reply(proposals, proposals_by_issue, preview_decisions,
                                                  cfg.model_dump(), language=language, violations=violations,
                                                  evidence=evidence)
            if violations:
                raise ReviewDecisionError(422, "; ".join(dict.fromkeys(violations)))

    decision_str = "approved" if action == "approve" else "rejected"
    if expected_ref:
        if target_issue.get("intent") == "unclear" and edited_text and edited_text.strip() != target_issue["draft_text"]:
            raise ReviewDecisionError(422, "Approve the proposed question as written or reject it.")
        ok = await record_turn_review_decision(
            ticket_id, tenant_id, expected_ref, str(issue_id), decision_str, decided_by,
            edited_text if action == "approve" else None, reason if action == "reject" else None,
        )
    else:
        ok = await upsert_issue_decision(
            ticket_id=ticket_id,
            issue_id=str(issue_id),
            tenant_id=tenant_id,
            decision=decision_str,
            decided_by=decided_by,
            edited_text=edited_text if action == "approve" else None,
            reject_reason=reason if action == "reject" else None,
        )
    if not ok:
        raise ReviewDecisionError(409, "Ticket decisions are locked after send.")

    decisions = await get_issue_decisions(ticket_id, tenant_id)
    return {
        "ok": True,
        "ticket_id": str(ticket_id),
        "issue_id": str(issue_id),
        "status": decision_str,
        "all_decided": len(decisions) >= len(proposals),
        "decided_count": len(decisions),
        "total_issues": len(proposals),
    }


async def finalize_if_all_decided(
    *,
    ticket_id: UUID,
    tenant_id: UUID,
    graph,
    decided_by: str,
    idempotent: bool = False,
) -> dict[str, Any]:
    """
    Shared finalize path: if every issue is decided, assemble the reply, recompute the hash,
    take the single send claim, send once through the graph auto_send node, and finalize ticket state.
    """
    existing_claim = await get_ticket_send_claim(ticket_id, tenant_id)
    if existing_claim and existing_claim.get("status") in {"sent", "no_send"}:
        return {
            "ok": True,
            "ticket_id": str(ticket_id),
            "all_decided": True,
            "already_claimed": True,
            "sent": existing_claim.get("status") == "sent",
            "final_message": existing_claim.get("final_message"),
            "resumed": False,
        }

    proposals = await _pending_proposals(ticket_id, tenant_id)
    if not proposals:
        # Decision rows may still exist even when proposals moved on; treat as non-pending.
        return {
            "ok": True,
            "ticket_id": str(ticket_id),
            "all_decided": False,
            "decided_count": 0,
            "total_issues": 0,
            "resumed": False,
            "sent": False,
        }

    decisions = await get_issue_decisions(ticket_id, tenant_id)
    if len(decisions) < len(proposals):
        return {
            "ok": True,
            "ticket_id": str(ticket_id),
            "all_decided": False,
            "decided_count": len(decisions),
            "total_issues": len(proposals),
            "resumed": False,
            "sent": False,
        }

    turn = proposals[0]
    language = (await _review_language(ticket_id, tenant_id)
                if any(d.get("decision") == "approved" for d in decisions.values()) else None)
    evidence = await read_evidence_chunks(tenant_id, [chunk for p in proposals for chunk in p.get("retrieved_chunk_ids") or []])
    if turn.get("turn_revision") is not None:
        turn_id, revision = turn["turn_id"], turn["turn_revision"]
        checkpoint = await begin_turn_review(ticket_id, tenant_id, turn_id, revision)
        if not checkpoint:
            raise ReviewDecisionError(409, "This draft is already being processed or was superseded.")
        result = {}
        try:
            decisions = await get_issue_decisions(ticket_id, tenant_id)
            if len(decisions) < len(proposals):
                return {"all_decided": False, "sent": False}
            cfg = await get_tenant_config(tenant_id)
            violations = []
            fingerprints = []
            final_message, target = assemble_ticket_reply(
                proposals, {str(p["issue_id"]): p for p in proposals}, decisions, cfg.model_dump(),
                language=language, violations=violations, fingerprints=fingerprints, evidence=evidence,
            )
            if violations:
                raise ReviewDecisionError(422, "; ".join(dict.fromkeys(violations)))
            result = await resume_graph(
                graph, checkpoint, "approve" if final_message else "reject", decided_by,
                final_message=final_message, final_hash=fingerprints[0] if fingerprints else "",
                use_final_message=True, ticket_status=target,
            )
            return {
                "ok": True, "ticket_id": str(ticket_id), "all_decided": True,
                "sent": bool(result.get("outbound_sent")), "resumed": bool(result),
                "final_message": final_message, "outbound_blocked": result.get("outbound_blocked"),
                "decided_count": len(decisions), "total_issues": len(proposals), "decisions": decisions,
            }
        finally:
            closed = "needs_human_reply" if result and not final_message else None
            await end_turn_review(ticket_id, tenant_id, turn_id, revision, closed)

    cfg = await get_tenant_config(tenant_id)
    proposals_by_issue = {str(p["issue_id"]): p for p in proposals}
    violations = []
    fingerprints = []
    final_message, target_status = assemble_ticket_reply(
        issues=proposals,
        proposals_by_issue=proposals_by_issue,
        decisions_by_issue=decisions,
        tenant_config=cfg.model_dump(),
        language=language, violations=violations, fingerprints=fingerprints, evidence=evidence,
    )
    if violations:
        raise ReviewDecisionError(422, "; ".join(dict.fromkeys(violations)))
    final_hash = fingerprints[0] if fingerprints else ""
    if final_message:
        ticket = await fetch_one(
            "SELECT sender FROM tickets WHERE id = %s AND tenant_id = %s", (ticket_id, tenant_id)
        )
        unsafe = unsafe_reply_reasons(final_message, (ticket or {}).get("sender"))
        if unsafe:
            await record_safety_hold(ticket_id, tenant_id, unsafe)
            raise ReviewDecisionError(422, "The assembled reply failed its safety check. Edit the draft before sending.")
    claim_status = "claimed" if final_message else "no_send"

    claimed = await try_claim_ticket_send(
        ticket_id=ticket_id,
        tenant_id=tenant_id,
        status=claim_status,
        final_message=final_message,
        final_hash=final_hash,
        claimed_by=decided_by,
    )
    if not claimed:
        if idempotent:
            latest = await get_ticket_send_claim(ticket_id, tenant_id)
            return {
                "ok": True,
                "ticket_id": str(ticket_id),
                "all_decided": True,
                "already_claimed": True,
                "sent": bool(latest and latest.get("status") == "sent"),
                "final_message": (latest or {}).get("final_message"),
                "ticket_status": target_status,
                "resumed": False,
                "decided_count": len(decisions),
                "total_issues": len(proposals),
            }
        raise ReviewDecisionError(409, "Ticket send has already been claimed.")

    thread_id = await get_ticket_thread_id(ticket_id, tenant_id)
    resumed = None
    if thread_id:
        resumed = await resume_graph(
            graph,
            thread_id,
            "approve" if final_message else "reject",
            decided_by,
            final_message=final_message,
            final_hash=final_hash,
            use_final_message=True,
        )

    sent = bool(final_message and (resumed or {}).get("outbound_sent"))
    if final_message and not sent and cfg.mode != "shadow":
        blocked = (resumed or {}).get("outbound_blocked") or "send_not_confirmed"
        if blocked not in {"send_claim_unavailable", "delivery_uncertain"}:
            await record_safety_hold(ticket_id, tenant_id, [blocked], manual=True)
        return {
            "ok": True, "ticket_id": str(ticket_id), "all_decided": True,
            "sent": False, "outbound_blocked": blocked, "resumed": bool(resumed),
        }

    await finalize_ticket_send_state(
        ticket_id=ticket_id,
        tenant_id=tenant_id,
        ticket_status=target_status,
        decisions_by_issue=decisions,
        claim_status="sent" if sent else "no_send",
    )

    return {
        "ok": True,
        "ticket_id": str(ticket_id),
        "all_decided": True,
        "already_claimed": False,
        "sent": sent,
        "ticket_status": target_status,
        "final_message": final_message,
        "final_hash": final_hash,
        "resumed": bool(resumed),
        "decided_count": len(decisions),
        "total_issues": len(proposals),
        "decisions": decisions,
    }


async def decide_turn_from_link(*, graph, ticket_id, tenant_id, action, review_ref, draft_hash):
    active = await active_turn_review(ticket_id, tenant_id)
    if not active or approval_ref(active["turn_id"], active["revision"]) != review_ref or active["draft_hash"] != draft_hash:
        raise ReviewDecisionError(409, "This draft was superseded. Open the latest approval link.")
    proposals = await _pending_proposals(ticket_id, tenant_id)
    if not proposals:
        raise ReviewDecisionError(409, "This draft is no longer pending.")
    for proposal in proposals:
        await submit_issue_decision(
            ticket_id=ticket_id, tenant_id=tenant_id, action=action, review_ref=review_ref,
            issue_id=str(proposal["issue_id"]), decided_by="email_link",
            reject_reason="Rejected by email reviewer" if action == "reject" else None,
        )
    return await finalize_if_all_decided(ticket_id=ticket_id, tenant_id=tenant_id, graph=graph, decided_by="email_link")


async def enqueue_slack_review_refresh(ticket_id: UUID, tenant_id: UUID) -> UUID | None:
    """Enqueue a slack_review_refresh job so the Slack review message stays current."""
    key = f"slack_review_refresh:{ticket_id}:{uuid.uuid4().hex}"
    return await enqueue_job(
        tenant_id=tenant_id,
        job_type="slack_review_refresh",
        idempotency_key=key,
        payload={"ticket_id": str(ticket_id), "tenant_id": str(tenant_id)},
        max_attempts=3,
    )


async def enqueue_slack_review_refresh_if_message_exists(ticket_id: UUID, tenant_id: UUID) -> UUID | None:
    review_message = await get_slack_review_message(ticket_id, tenant_id)
    if not review_message:
        return None
    return await enqueue_slack_review_refresh(ticket_id, tenant_id)
