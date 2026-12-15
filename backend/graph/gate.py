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


@dataclass(frozen=True)
class GateConfig:
    auto_send_max_distance: float = 0.50
    never_auto_send_categories: frozenset = frozenset({"billing", "security"})
    vip_senders: tuple[str, ...] = ()
    escalation_keywords: tuple[str, ...] = ()
    banned_phrases: tuple[str, ...] = ()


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


def _check_issue(key, issue, chunks, draft, config):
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
    if not text.strip():
        reasons.append(f"{tag}: empty draft text")
    if UUID_PATTERN.search(text):
        reasons.append(f"{tag}: draft text contains a raw chunk id")
    banned = find_banned_phrases(text, config.banned_phrases)
    if banned:
        reasons.append(f"{tag}: draft contains banned phrase(s): {', '.join(banned)}")

    cited = [str(c) for c in (draft["citations"] or [])]
    if not cited:
        reasons.append(f"{tag}: no citations")

    distance_by_id = {str(c["chunk_id"]): c["distance"] for c in chunks}
    if not distance_by_id:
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
        )
    )

    if not issues:
        reasons.append("no issues on the ticket")

    drafts = {d["issue_id"]: d for d in (draft_results or [])}
    expected_keys = {str(i) for i in range(len(issues))}
    extra = set(drafts) - expected_keys
    if extra:
        reasons.append(f"drafts for unknown issues: {sorted(extra)}")

    for idx, issue in enumerate(issues):
        key = str(idx)
        issue_reasons, score = _check_issue(key, issue, retrieved_results.get(key, []), drafts.get(key), config)
        reasons.extend(issue_reasons)
        if score is not None:
            scores.append(score)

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
    config = GateConfig(
        auto_send_max_distance=float(tenant_cfg.get("auto_send_max_distance", 0.50)),
        never_auto_send_categories=frozenset(
            tenant_cfg.get("never_auto_send_categories", ("billing", "security"))
        ),
        vip_senders=tuple(tenant_cfg.get("vip_senders") or ()),
        escalation_keywords=tuple(tenant_cfg.get("escalation_keywords") or ()),
        banned_phrases=tuple(tenant_cfg.get("banned_phrases") or ()),
    )
    decision = run_gate(
        state.get("issues") or [],
        state.get("retrieved_results") or {},
        state.get("draft_results"),
        config=config,
        ticket_text=state.get("ticket_text"),
        sender=state.get("sender"),
        has_attachments=bool(state.get("has_attachments")),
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