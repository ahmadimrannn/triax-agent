import hashlib
import json
import re
from dataclasses import dataclass
from typing import Literal, TypedDict

from utils.safety import (
    detect_prompt_injection,
    find_banned_phrases,
    find_escalation_reasons,
)
# Import the social reply checker for the social gate rule.
from graph.social_check import check_social_reply
from graph.inbound_safety import unsafe_reply_reasons


@dataclass(frozen=True)
class GateConfig:
    auto_send_max_distance: float = 0.50
    never_auto_send_categories: frozenset = frozenset({"billing", "security"})
    vip_senders: tuple[str, ...] = ()
    escalation_keywords: tuple[str, ...] = ()
    banned_phrases: tuple[str, ...] = ()
    # Allow auto-send for tickets with only smalltalk or thanks issues.
    smalltalk_auto_send: bool = False


UUID_PATTERN = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)

_EMPTY_UNCOVERED_SENTINELS = frozenset({"", "none", "n/a", "na", "nothing", "nil"})


def normalize_uncovered_aspects(value) -> list[str]:
    """Convert stored strings or lists into a clean list of real uncovered items."""
    if value is None:
        return []
    if isinstance(value, list):
        items = []
        for item in value:
            s = str(item).strip()
            if s.lower() not in _EMPTY_UNCOVERED_SENTINELS:
                items.append(s)
        return items
    if isinstance(value, str):
        s = value.strip()
        if s.startswith("["):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, list):
                    return normalize_uncovered_aspects(parsed)
            except (ValueError, TypeError):
                pass
        if s.lower() in _EMPTY_UNCOVERED_SENTINELS:
            return []
        return [s]
    s = str(value).strip()
    return [] if s.lower() in _EMPTY_UNCOVERED_SENTINELS else [s]


class GateDecision(TypedDict):
    route: Literal["auto_send", "human_review"]
    reasons: list[str]
    ticket_score: float | None
    threshold: float
    draft_hash: str


class GateBypassError(Exception):
    pass


def draft_fingerprint(draft_results):
    parts = sorted((str(d["issue_id"]), d["draft_text"]) for d in (draft_results or []))
    return hashlib.sha256(json.dumps(parts).encode("utf-8")).hexdigest()


def _check_issue(key, issue, chunks, draft, config, commerce=None):
    tag = f"issue {key}"
    reasons = []
    score = None

    if issue["category"] in config.never_auto_send_categories:
        reasons.append(f"{tag}: category '{issue['category']}' is always reviewed")
    if issue.get("is_angry"):
        reasons.append(f"{tag}: angry customer sentiment detected")

    if draft is None:
        reasons.append(f"{tag}: no draft")
        return reasons, score

    if draft["status"] != "ok":
        reasons.append(f"{tag}: draft status '{draft['status']}'")
        return reasons, score

    if draft["category"] != issue["category"]:
        reasons.append(f"{tag}: draft category '{draft['category']}' differs from triage category '{issue['category']}'")
    if draft["grounding_status"] != "grounded":
        reasons.append(f"{tag}: grounding '{draft['grounding_status']}'")
    if normalize_uncovered_aspects(draft.get("uncovered_aspects")):
        reasons.append(f"{tag}: has uncovered aspects")

    text = draft["draft_text"] or ""
    if re.search(r"\b(?:we found nothing|we could not find (?:any|your) orders?|no orders? found)\b", text, re.I):
        reasons.append("banned_empty_result_phrase")
    if not text.strip():
        reasons.append(f"{tag}: empty draft text")
    if UUID_PATTERN.search(text):
        reasons.append(f"{tag}: draft text contains a raw chunk id")
    banned = find_banned_phrases(text, config.banned_phrases)
    if banned:
        reasons.append(f"{tag}: draft contains banned phrase(s): {', '.join(banned)}")

    connector_grounded = False
    if commerce and draft.get("grounding_type") == "connector_data":
        try:
            from connectors.orders import Order
            from connectors.commerce_rules import render_order_facts, order_auto_send_holds
            order = Order.model_validate(commerce.get("order"))
            from connectors.tool_facts import ToolFact, check_order_fact
            facts = [ToolFact.model_validate(f) for f in commerce.get("tool_facts", [])]
            matches = [f for f in facts if f.source_id.startswith("order:") and f.source_id in (draft.get("tool_citations") or [])]
            fact_errors = check_order_fact(text, matches[0], commerce.get("customer_id"), draft.get("tool_citations") or []) if len(matches) == 1 else ["unverified_fact:source"]
            if any(f.customer_id != str(commerce.get("customer_id")) for f in facts if f.source_id in (draft.get("tool_citations") or [])) or set(draft.get("tool_citations") or []) - {f.source_id for f in facts}:
                fact_errors.append("unverified_fact:source")
            reasons.extend(fact_errors)
            intent = commerce.get("intent")
            expected = render_order_facts(order, intent)
            connector_grounded = bool(not fact_errors and expected and text == expected and commerce.get("recipient_verified") is True and
                not order_auto_send_holds(intent=intent, verified=True, matched=[order], healthy=True,
                                          required_fields=("order_id", "placed_at", "items", "totals", "currency", "payment_status", "fulfilment_status", "refund_status"), draft=text))
        except Exception:
            connector_grounded = False
        if not connector_grounded:
            reasons.append(f"{tag}: connector_facts_unverified")
    cited = [str(c) for c in (draft["citations"] or [])]
    if not cited and not connector_grounded:
        reasons.append(f"{tag}: no citations")

    distance_by_id = {str(c["chunk_id"]): c["distance"] for c in chunks}
    if not distance_by_id and not connector_grounded:
        reasons.append(f"{tag}: no retrieved chunks")
    if any(c not in distance_by_id for c in cited):
        reasons.append(f"{tag}: cites a chunk that was not retrieved")

    cited_distances = [distance_by_id[c] for c in cited if c in distance_by_id]
    if cited_distances:
        score = max(cited_distances)
        if score > config.auto_send_max_distance:
            reasons.append(f"{tag}: worst cited distance {score:.4f} is above {config.auto_send_max_distance}")

    return reasons, score


def decide(
    issues,
    retrieved_results,
    draft_results,
    config=GateConfig(),
    *,
    ticket_text: str | None = None,
    sender: str | None = None,
    has_attachments: bool = False,
    commerce: dict | None = None,
    crm_customer: dict | None = None,
) -> GateDecision:
    reasons = []
    scores = []

    if has_attachments:
        reasons.append("ticket has attachment")

    if detect_prompt_injection(ticket_text):
        reasons.append("prompt injection pattern detected")

    reasons.extend(
        find_escalation_reasons(
            ticket_text,
            sender,
            vip_senders=config.vip_senders,
            escalation_keywords=config.escalation_keywords,
            crm_customer=crm_customer,
        )
    )

    if not issues:
        reasons.append("no issues on the ticket")

    drafts = {d["issue_id"]: d for d in (draft_results or [])}
    expected_keys = {str(i) for i in range(len(issues))}
    extra = set(drafts) - expected_keys
    if extra:
        reasons.append(f"drafts for unknown issues: {sorted(extra)}")
    for key, draft in drafts.items():
        reasons.extend(f"issue {key}: {reason}" for reason in unsafe_reply_reasons(draft.get("draft_text") or "", sender))

    # Collect issue intents for the new rules.
    issue_intents = []
    # Check each issue by intent.
    for idx, issue in enumerate(issues):
        key = str(idx)
        # Default old issues to real_issue.
        intent = issue.get("intent") or "real_issue"
        if intent != "real_issue" and issue.get("is_angry"):
            reasons.append(f"issue {key}: angry customer sentiment detected")
        # Store the intent for the social only rule.
        issue_intents.append(intent)
        # Real issues use the existing gate checks.
        if intent == "real_issue":
            # Run existing checks.
            issue_reasons, score = _check_issue(key, issue, retrieved_results.get(key, []), drafts.get(key), config, commerce if len(issues) == 1 else None)
            # Add the new no evidence code when grounding is insufficient.
            issue_draft = drafts.get(key)
            # Read grounding only when a draft exists.
            if issue_draft is not None and issue_draft.get("grounding_status") == "insufficient_evidence":
                # Add the explicit hold code.
                issue_reasons.append(f"issue {key}: no_evidence_holding_reply")
            # Add the reasons.
            reasons.extend(issue_reasons)
            # Store the score when present.
            if score is not None:
                # Keep the score.
                scores.append(score)
        # Unclear issues always hold.
        elif intent == "unclear":
            # Add the unclear hold code.
            reasons.append(f"issue {key}: unclear_review")
        # Out of scope issues always hold.
        elif intent == "out_of_scope":
            # Add the out of scope hold code.
            reasons.append(f"issue {key}: out_of_scope_review")
        # Smalltalk and thanks issues are checked by the social rule below.
        else:
            # No per issue hold reason for social issues.
            continue

    # Handle tickets where every issue is social.
    if issues and all(intent in {"smalltalk", "thanks"} for intent in issue_intents):
        # Check the tenant auto send switch.
        if not config.smalltalk_auto_send:
            # Hold when auto send is off.
            reasons.append("social_review_mode: smalltalk auto-send is disabled")
        # Check every social reply.
        for idx, intent in enumerate(issue_intents):
            # Read the issue id key.
            key = str(idx)
            # Read its draft.
            draft = drafts.get(key)
            # Missing draft holds.
            if draft is None:
                # Add the hold reason.
                reasons.append(f"social_review_mode: issue {key} social reply is missing")
                # Next issue.
                continue
            # Failed drafts hold.
            if draft.get("status") != "ok":
                # Add the hold reason.
                reasons.append(f"social_review_mode: issue {key} social reply status '{draft.get('status')}'")
                # Next issue.
                continue
            # Run the social reply check.
            check = check_social_reply(draft.get("draft_text") or "")
            # Hold when any reply fails.
            if not check.passed:
                # Add a clear reason code.
                reasons.append(f"social_review_mode: issue {key} social reply failed check ({check.reason})")

    return {
        "route": "human_review" if reasons else "auto_send",
        "reasons": reasons,
        "ticket_score": max(scores) if scores else None,
        "threshold": config.auto_send_max_distance,
        "draft_hash": draft_fingerprint(draft_results),
    }


def run_gate(
    issues,
    retrieved_results,
    draft_results,
    config=GateConfig(),
    *,
    ticket_text: str | None = None,
    sender: str | None = None,
    has_attachments: bool = False,
    commerce: dict | None = None,
    crm_customer: dict | None = None,
) -> GateDecision:
    try:
        return decide(
            issues,
            retrieved_results,
            draft_results,
            config,
            ticket_text=ticket_text,
            sender=sender,
            has_attachments=has_attachments,
            commerce=commerce,
            crm_customer=crm_customer,
        )
    except Exception as e:
        return {
            "route": "human_review",
            "reasons": [f"gate_error: {type(e).__name__}: {e}"],
            "ticket_score": None,
            "threshold": config.auto_send_max_distance,
            "draft_hash": "",
        }


def gate_node(state):
    tenant_cfg = state.get("tenant_config") or {}
    crm_vip = state.get("crm_vip")
    config = GateConfig(
        auto_send_max_distance=float(tenant_cfg.get("auto_send_max_distance", 0.50)),
        never_auto_send_categories=frozenset(
            tenant_cfg.get("never_auto_send_categories", ("billing", "security"))
        ),
        vip_senders=tuple(tenant_cfg.get("vip_senders") or ()),
        escalation_keywords=tuple(tenant_cfg.get("escalation_keywords") or ()),
        banned_phrases=tuple(tenant_cfg.get("banned_phrases") or ()),
        # Read the social auto send switch from tenant config.
        smalltalk_auto_send=bool(tenant_cfg.get("smalltalk_auto_send", False)),
    )
    decision = run_gate(
        state.get("issues") or [],
        state.get("retrieved_results") or {},
        state.get("draft_results"),
        config=config,
        ticket_text=state.get("ticket_text"),
        sender=state.get("sender"),
        has_attachments=bool(state.get("has_attachments")),
        commerce=state.get("commerce"),
        crm_customer=state.get("customer") if isinstance(crm_vip, dict) and crm_vip.get("connected") is True else None,
    )
    return {"gate_decision": decision}


def route_after_gate(state):
    decision = state.get("gate_decision")
    if isinstance(decision, dict) and decision.get("route") == "auto_send":
        return "auto_send"
    return "human_review"


def verify_approval(state):
    decision = state.get("gate_decision")
    if not isinstance(decision, dict) or decision.get("route") != "auto_send":
        raise GateBypassError("auto_send was reached without an auto_send decision from the gate")
    if decision.get("reasons"):
        raise GateBypassError("gate decision says auto_send but still lists review reasons")
    final_reply_text = state.get("final_reply_text")
    if final_reply_text is not None:
        current_hash = hashlib.sha256(str(final_reply_text).encode("utf-8")).hexdigest()
    else:
        try:
            current_hash = draft_fingerprint(state.get("draft_results"))
        except Exception as e:
            raise GateBypassError(f"could not fingerprint the drafts: {e!r}") from e
    if decision.get("draft_hash") != current_hash:
        raise GateBypassError("the drafts changed after the gate approved them")
    return decision
