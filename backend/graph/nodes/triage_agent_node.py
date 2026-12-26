import logging

from config.llm import model, rate_limited_ainvoke
from config.settings import LLM_MODEL_NAME, URGENCY_RANK
from config.tenant_config import get_tenant_config

from graph.state.state import AgentState
from graph.schemas.schemas import TriageAgentSchema
from graph.prompts.prompts import generate_triage_agent_prompt
# Import the deterministic intent guard.
from graph.intent_guard import apply_intent_guard
from tools.database.conversations import persist_turn_issues, persist_turn_language
from graph.language import select_language
from evals.eval_core.quota import QuotaExceededError

from tools.database.ticket_actions import (
    get_ticket_id_by_external_ticket,
    ticket_has_issues,
    update_ticket_thread_for_retry,
    update_admitted_ticket,
    write_ticket,
    write_ticket_issues,
)
from tools.database.get_tenant_name import get_tenant_name
from tools.database.token_usage import log_token_usage

logger = logging.getLogger(__name__)

triage_structured_llm = model.with_structured_output(TriageAgentSchema)

 
def pick_primary_issue(issues: list[dict]) -> dict:
    """
        Given a list of issues from triage, pick the one that represents the
        ticket as a whole for the tickets table's existing category/urgency
        columns. Highest urgency wins. If two issues tie on urgency, the
        first one triage returned wins, so this is deterministic instead of
        picking whichever dict happens to sort first in memory.
    """
    return max(
        issues,
        key=lambda issue: URGENCY_RANK.get(issue["urgency"], 0),
    )

async def triage_agent_node(state: AgentState):
    """
        Classifies an incoming support ticket into one or more issues using
        structured LLM output, persists the ticket (tagged with its primary
        issue's category/urgency) and persists every individual issue.
    """

    tenant_id = state["tenant_id"]
    ticket_text = state["ticket_text"]
    source = state.get("source")
    external_id = state.get("external_id")
    thread_ref = state.get("thread_ref")
    source_integration_id = state.get("source_integration_id")
    source_resource_id = state.get("source_resource_id")
    external_ticket_id = state.get("external_ticket_id")
    external_thread_id = state.get("external_thread_id")
    source_meta = state.get("source_meta") or {}
    thread_id = state.get("thread_id")

    res = await get_tenant_name(tenant_id)
    tenant_name = res.get("name")
    tenant_cfg = await get_tenant_config(tenant_id)
    message_text = state.get("message_body") or ticket_text

    # Pass the tenant scope into the triage prompt.
    prompt = generate_triage_agent_prompt(
        ticket_text,
        categories=tenant_cfg.categories,
        scope_description=tenant_cfg.scope_description,
        recent_messages=state.get("recent_messages"),
        pending_question=state.get("pending_question"),
        required_field=state.get("required_field"),
        kb_language=tenant_cfg.kb_language,
    )

    token_usage: dict[str, int] = {}
    try:
        response = await rate_limited_ainvoke(triage_structured_llm, prompt, token_usage_out=token_usage)

        # Guard every issue before saving it.
        issues = []
        # Loop over each model issue.
        for issue in response.issues:
            # Convert to a plain dict.
            raw_issue = issue.model_dump()
            # Apply the deterministic guard.
            guarded = apply_intent_guard(raw_issue, tenant_cfg)
            # Normalize social fields for this intent.
            if guarded.get("intent") not in {"smalltalk", "thanks"}:
                # Clear kind for non social intents.
                guarded["smalltalk_kind"] = None
            # Smalltalk without a kind becomes other so it can use the LLM path.
            if guarded.get("intent") == "smalltalk" and not guarded.get("smalltalk_kind"):
                # Set the fallback kind.
                guarded["smalltalk_kind"] = "other"
            # Keep the guarded issue.
            issues.append(guarded)
    except QuotaExceededError:
        raise
    except Exception as e:
        logger.exception(
            "Triage classification failed | tenant_id=%s",
            tenant_id,
        )
        raise RuntimeError(
            "Triage classification failed."
        ) from e

    if not issues:
        raise RuntimeError(
            f"Triage agent returned zero issues | tenant_id={tenant_id}"
        )

    primary = pick_primary_issue(issues)

    if state.get("turn_id"):
        language, confident = await persist_turn_language(
            state, response.language, getattr(response, "language_unsure", True)
        )
    else:
        language, confident = select_language(message_text, response.language, getattr(response, "language_unsure", True))
    language_safety_flags = [flag for flag in (
        "asks_to_bypass_review", "looks_automated", "contains_system_instruction"
    ) if getattr(response, flag, False)]

    try:
        ticket_id = state.get("ticket_id") if state.get("intake_proceed") else None
        if state.get("turn_id"):
            await persist_turn_issues(state, primary, issues)
        elif ticket_id:
            await update_admitted_ticket(ticket_id, tenant_id, primary["category"], primary["urgency"])
        # Slack job retries reuse the existing ticket row instead of colliding on the unique index.
        if not ticket_id and source == "slack" and source_integration_id and external_ticket_id:
            ticket_id = await get_ticket_id_by_external_ticket(
                tenant_id, source_integration_id, external_ticket_id
            )
            if ticket_id:
                await update_ticket_thread_for_retry(ticket_id, tenant_id, thread_id)

        if ticket_id is None:
            ticket_id = await write_ticket(
                ticket_text=ticket_text,
                tenant_id=tenant_id,
                category=primary['category'],
                urgency=primary['urgency'],
                source=source,
                external_id=external_id,
                thread_ref=thread_ref,
                thread_id=thread_id,
                sender=state.get("sender"),
                subject=state.get("subject"),
                source_integration_id=source_integration_id,
                source_resource_id=source_resource_id,
                external_ticket_id=external_ticket_id,
                external_thread_id=external_thread_id,
                source_meta=source_meta,
            )

        if not state.get("turn_id") and not await ticket_has_issues(ticket_id, tenant_id):
            await write_ticket_issues(
                ticket_id=ticket_id,
                issues=issues
            )

        if token_usage.get("total_tokens", 0) > 0:
            await log_token_usage(
                ticket_id=ticket_id,
                tenant_id=tenant_id,
                node_name="triage_agent",
                model=LLM_MODEL_NAME,
                input_tokens=token_usage.get("input_tokens", 0),
                output_tokens=token_usage.get("output_tokens", 0),
                total_tokens=token_usage.get("total_tokens", 0),
            )

    except Exception as e:
        logger.exception(
            "Failed to persist ticket | tenant_id=%s",
            tenant_id,
        )
        raise RuntimeError(
            "Failed to persist ticket."
        ) from e

    logger.info(
        "Ticket created | tenant_id=%s ticket_id=%s issue_count=%d primary_category=%s",
        tenant_id,
        ticket_id,
        len(issues),
        primary["category"],
    )

    return {
        "ticket_id": ticket_id,
        "tenant_name": tenant_name,
        "tenant_config": tenant_cfg.model_dump(),
        "language": language,
        "language_unsure": not confident,
        "language_safety_flags": language_safety_flags,
        "issues": issues,
        "answers_pending_question": getattr(response, "answers_pending_question", False),
    }
