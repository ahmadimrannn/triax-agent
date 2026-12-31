import logging
import re

from graph.assembler import assemble_ticket_reply, customer_name, retrieved_evidence
from graph.gate import verify_approval
from graph.language import latin_language_conflict, non_english_send_hold
from graph.inbound_safety import unsafe_reply_reasons
from graph.state.state import AgentState
from integrations.base import NormalizedTicket
from integrations.auth_failure import outbound_authentication_failure
from integrations.registry import ADAPTER_REGISTRY, get_adapter
from tools import db_pool
from tools.database.conversations import finish_turn_send, record_turn_hold, reserve_turn_send
from tools.database.outbound_log import log_outbound_send
from tools.database.proposals import update_ticket_send_claim_status
from tools.database.inbound_safety import record_safety_hold, reserve_outbound
from tools.database.ticket_actions import mark_ticket_send_failed, mark_ticket_send_recovered


logger = logging.getLogger(__name__)


async def auto_send_node(state: AgentState, *, _reserved_retry: tuple[NormalizedTicket, str] | None = None):
    # This keyword-only path is used solely after retry_delivery has verified the
    # evidence and atomically reserved the operator-confirmed retry. Graph input
    # cannot populate keyword arguments, and the normal path retains its gate.
    if _reserved_retry is not None:
        retry_ticket, retry_text = _reserved_retry
        return await get_adapter(retry_ticket.source, retry_ticket.tenant_id).send_reply(retry_ticket, retry_text)

    verify_approval(state)

    if latin_language_conflict(state.get("message_body") or state.get("ticket_text") or "", state.get("language")):
        return {"outbound_blocked": "language_unsure", "outbound_sent": False}

    if non_english_send_hold(state.get("message_body") or state.get("ticket_text") or "", state.get("language"),
                             state.get("tenant_config") or {}):
        return {"outbound_blocked": "non_english_review_only", "outbound_sent": False}

    mode = (state.get("tenant_config") or {}).get("mode", "auto")
    if mode == "shadow":
        logger.info("Shadow mode suppressed auto-send | ticket_id=%s", state.get("ticket_id"))
        if state.get("turn_id"):
            await record_turn_hold(state, ["shadow_mode"], manual=True)
        return {
            "auto_send_reason": "Shadow mode: would have auto-sent (suppressed)"
        }

    source = state.get("source")
    tenant_id = state.get("tenant_id")
    ticket_id = state.get("ticket_id")
    if state.get("final_reply_text") is not None:
        reply_text = str(state["final_reply_text"])
    else:
        return {"outbound_blocked": "unassembled_reply", "outbound_sent": False}

    waiting_action = any(item.get("status") == "waiting_approval"
                         for item in (state.get("procedure_results") or {}).values())
    if waiting_action:
        fixed = "We are confirming the details and will follow up."
        if (fixed not in reply_text or re.search(r"\b(?:refund\w*|credit\w*|reship\w*|replacement\w*|"
                                                r"cancell?ed|completed|processed)\b", reply_text, re.I)):
            return {"outbound_blocked": "unsafe_action_holding_reply", "outbound_sent": False}

    if str(state.get("clarification_field") or "").startswith("procedure:"):
        question = state.get("procedure_question") or ""
        if not question or question not in reply_text:
            return {"outbound_blocked": "procedure_question_changed", "outbound_sent": False}

    disclosure_reasons = unsafe_reply_reasons(reply_text, state.get("sender"))
    if disclosure_reasons:
        if ticket_id and tenant_id and db_pool.pool is not None:
            if state.get("turn_id"):
                await record_turn_hold(state, disclosure_reasons, manual=True)
            else:
                await record_safety_hold(ticket_id, tenant_id, disclosure_reasons, manual=True)
        return {"outbound_blocked": disclosure_reasons[0], "outbound_sent": False}

    style_reasons = []
    fingerprints = []
    reply_text, _ = assemble_ticket_reply([], {}, {}, state.get("tenant_config"), language=state.get("language"),
                                           violations=style_reasons, preassembled_reply=reply_text,
                                           fingerprints=fingerprints, evidence=retrieved_evidence(state),
                                           name=customer_name(state.get("sender")))
    if style_reasons:
        if ticket_id and tenant_id and db_pool.pool is not None:
            if state.get("turn_id"):
                await record_turn_hold(state, style_reasons, manual=True)
            else:
                await record_safety_hold(ticket_id, tenant_id, style_reasons, manual=True)
        return {"outbound_blocked": style_reasons[0], "outbound_sent": False}

    if source and source in ADAPTER_REGISTRY and reply_text and state.get("external_id"):
        ticket_meta = dict(state.get("ticket_meta") or {})
        source_meta = dict(state.get("source_meta") or {})
        source_integration_id = state.get("source_integration_id")
        if source_integration_id is not None:
            ticket_meta.setdefault("integration_id", str(source_integration_id))
        ticket = NormalizedTicket(
            tenant_id=tenant_id,
            source=source,
            external_id=state["external_id"],
            thread_ref=state.get("thread_ref") or state.get("external_thread_id"),
            sender=state.get("sender") or "unknown",
            subject=state.get("subject") or "",
            body=state.get("ticket_text") or "",
            has_attachments=bool(state.get("has_attachments")),
            metadata=ticket_meta,
            source_integration_id=source_integration_id,
            source_resource_id=state.get("source_resource_id"),
            external_ticket_id=state.get("external_ticket_id"),
            external_thread_id=state.get("external_thread_id"),
            source_meta=source_meta,
            safety_context=state.get("safety_context") or {},
        )

        if not ticket_id or not tenant_id or db_pool.pool is None:
            return {"outbound_blocked": "missing_send_state", "outbound_sent": False}

        turn_id = state.get("turn_id")
        commerce = state.get("commerce") if not state.get("human_review_reason") and any(d.get("grounding_type") == "connector_data" for d in (state.get("draft_results") or [])) else None
        if turn_id:
            blocked = await reserve_turn_send(
                ticket_id, tenant_id, turn_id, state["turn_revision"], reply_text, fingerprints[0],
                **({"commerce": commerce} if commerce else {}),
                route={
                    "source": source,
                    "source_integration_id": str(source_integration_id) if source_integration_id else None,
                    "thread_ref": ticket.thread_ref,
                    "thread_id": state.get("thread_id"),
                    "external_id": ticket.external_id,
                    "sender": ticket.sender,
                    "source_meta": {"channel_id": source_meta.get("channel_id")},
                    "subject": ticket.subject,
                    "ticket_meta": {
                        key: ticket_meta.get(key) for key in ("mailbox_sender", "message_id_header", "references_header")
                    },
                    "mailbox_account": ticket.safety_context.get("account"),
                    "clarification_field": state.get("clarification_field"),
                    "procedure_wait_days": (state.get("tenant_config") or {}).get("procedure_wait_days", 3),
                    "human_review_reason": state.get("human_review_reason"),
                    "commerce": commerce,
                    "final_ticket_status": state.get("final_ticket_status"),
                    "language": state.get("language"),
                    "evidence_chunk_ids": [str(chunk.get("chunk_id"))
                        for chunks in (state.get("retrieved_results") or {}).values() for chunk in chunks or []
                        if chunk.get("chunk_id")],
                },
            )
        else:
            blocked = await reserve_outbound(ticket_id, tenant_id, reply_text, fingerprints[0], **({"commerce": commerce} if commerce else {}))
        if blocked:
            if blocked not in {"send_claim_unavailable", "stale_turn"}:
                if turn_id:
                    await record_turn_hold(state, [blocked], manual=True)
                else:
                    await record_safety_hold(ticket_id, tenant_id, [blocked], manual=True)
            return {"outbound_blocked": blocked, "outbound_sent": False}

        adapter = get_adapter(source, tenant_id)
        auth_failure = None
        try:
            message_id = await adapter.send_reply(ticket, reply_text)
        except Exception as exc:
            logger.warning("Provider send outcome uncertain | ticket_id=%s source=%s", ticket_id, source)
            auth_failure = outbound_authentication_failure(source, exc)
            message_id = None

        if turn_id:
            await finish_turn_send(state, reply_text, message_id)
            if not message_id:
                if auth_failure:
                    raise auth_failure
                return {"outbound_blocked": "delivery_uncertain", "outbound_sent": False}
        elif not message_id:
            await record_safety_hold(ticket_id, tenant_id, ["delivery_uncertain"], manual=True)
            await mark_ticket_send_failed(ticket_id, tenant_id, "Provider delivery could not be confirmed.")
            if auth_failure:
                raise auth_failure
            return {"outbound_blocked": "delivery_uncertain", "outbound_sent": False}

        else:
            await log_outbound_send(ticket_id=ticket_id, source=source, message_id=message_id)
            await update_ticket_send_claim_status(ticket_id, tenant_id, "sent")
            await mark_ticket_send_recovered(ticket_id, tenant_id)
            crm = state.get("crm_contact") or {}
            if crm.get("contact_id") and crm.get("connector_id"):
                try:
                    from tools.database.jobs import enqueue_job
                    await enqueue_job(tenant_id, "crm_note", f"crm-note:{ticket_id}:{crm['connector_id']}",
                                      {"ticket_id": str(ticket_id), "outcome": "human-approved" if state.get("human_review_reason") else "auto-answered", "connector_id": crm["connector_id"], "connector_generation": crm["connector_generation"], "contact_id": crm["contact_id"]})
                except Exception:
                    logger.error("Could not queue CRM note | ticket_id=%s", ticket_id)
        if state.get("human_review_reason") and message_id:
            try:
                from connectors.shadow_report import record_shadow_comparison
                await record_shadow_comparison(state, reply_text)
            except Exception:
                logger.warning("Could not record shadow comparison | ticket_id=%s", ticket_id)
        logger.info("Sent reply | ticket_id=%s source=%s message_id=%s", ticket_id, source, message_id)
        return {"outbound_sent": True, "auto_send_reason": "Reply sent."}

    return {
        "auto_send_reason": "Auto sending the ticket. Because the decision is auto_send"
    }
