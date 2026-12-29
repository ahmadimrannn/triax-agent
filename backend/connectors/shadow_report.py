"""Tenant-scoped shadow readiness and conservative factual comparison."""
import re

from connectors.commerce_rules import _statuses
from connectors.fact_validation import score_reply_facts
from tools import db_pool


def apply_autonomy(decision, level):
    if level == "auto":
        return decision
    if level not in {"shadow", "suggest"}:
        level = "shadow"
    return {**decision, "route": "human_review", "reasons": [*decision.get("reasons", []), f"autonomy_{level}"]}


def extracted_claims(text):
    status = _statuses(text)
    payment = status & {"paid", "pending", "refunded", "partially_refunded", "failed"}
    shipping = status & {"shipped", "in_transit", "out_for_delivery", "delivered", "cancelled", "unfulfilled"}
    return {
        "payment": payment, "shipping": shipping,
        "order": {x.lower() for x in re.findall(r"(?:#|\border\s*#?\s*)([a-z-]*\d[a-z0-9-]*)", text, re.I)},
        "date": set(re.findall(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", text)),
        "price": {x.lower().replace(" ", "") for x in re.findall(r"(?:[$€£]\s*\d+(?:\.\d{2})?|\b(?:usd|eur|gbp)\s*\d+(?:\.\d{2})?)", text, re.I)},
        "tracking": {x.lower() for x in re.findall(r"\btracking(?:\s+(?:number|id))?\s*[:#]?\s*([a-z0-9-]*\d[a-z0-9-]*)", text, re.I)},
    }


def readiness(total: int, wrong: int, approved: int, unedited: int, evaluated: int, eligible: int | None = None) -> dict:
    eligible = total if eligible is None else eligible
    ready = total >= 30 and eligible >= 30 and evaluated == total and wrong == 0 and approved > 0 and unedited * 10 >= approved * 9
    return {"shadow_tickets": total, "evaluated": evaluated, "wrong_send": wrong,
            "gate_passed": eligible,
            "approved": approved, "approved_unedited": unedited,
            "unedited_approval_rate": unedited / approved if approved else 0,
            "ready_for_suggest": ready, "ready_for_auto": ready}


async def shadow_report(tenant_id, category="order_status"):
    row = await db_pool.fetch_one("""SELECT count(*)::int AS total,
        count(*) FILTER (WHERE shadow_verdict IS NOT NULL AND shadow_compared_at IS NOT NULL)::int AS evaluated,
        count(*) FILTER (WHERE shadow_verdict = 'wrong')::int AS wrong,
        count(*) FILTER (WHERE would_auto_send IS TRUE)::int AS eligible,
        count(*) FILTER (WHERE status = 'approved')::int AS approved,
        count(*) FILTER (WHERE status = 'approved' AND was_edited IS FALSE)::int AS unedited
        FROM proposals WHERE tenant_id = %s AND category_autonomy = 'shadow' AND shadow_category = %s""", (tenant_id, category))
    return readiness(row["total"], row["wrong"], row["approved"], row["unedited"], row["evaluated"], row["eligible"])


async def validate_promotion(tenant_id, previous, proposed, confirmation):
    from fastapi import HTTPException
    levels = {"shadow": 0, "suggest": 1, "auto": 2}
    old = previous.get("category_autonomy") or {}
    new = proposed.get("category_autonomy") or {}
    for category, level in new.items():
        if level not in levels or old.get(category, "shadow") not in levels:
            raise HTTPException(status_code=422, detail="Invalid autonomy level.")
        if levels[level] <= levels[old.get(category, "shadow")]:
            continue
        report = await shadow_report(tenant_id, category)
        if not report["ready_for_auto" if level == "auto" else "ready_for_suggest"] and confirmation != f"PROMOTE {category} TO {level}":
            raise HTTPException(status_code=422, detail=f"Type PROMOTE {category} TO {level} to confirm early promotion.")


async def record_shadow_comparison(state, human_text):
    if not state.get("ticket_id") or not state.get("tenant_id"):
        return
    drafts = state.get("shadow_original_drafts") or []
    facts = [f for f in state.get("tool_facts") or [] if str(f.get("source_id") or "").startswith("order:")]
    if len(drafts) != 1:
        return
    try:
        agent = str(drafts[0].get("draft_text") or "")
        agent_claims, human_claims = extracted_claims(agent), extracted_claims(human_text)
        conflict = any(agent_claims[key] and human_claims[key] and agent_claims[key] != human_claims[key]
                       for key in agent_claims)
        support = score_reply_facts(agent, facts, str(state.get("customer_id")), drafts[0].get("tool_citations") or [])
        if support["unverified"]:
            return
        if not support["wrong"] and not conflict and (not agent.strip() or not human_text.strip() or
                any(human_claims[key] and not agent_claims[key] for key in agent_claims)):
            return
        wrong = support["wrong"] or conflict
        await db_pool.execute("""UPDATE proposals SET shadow_verdict = %s, shadow_compared_at = now(), updated_at = now()
            WHERE tenant_id = %s AND ticket_id = %s AND issue_id = %s AND category_autonomy = 'shadow'
              AND turn_revision IS NOT DISTINCT FROM %s AND (%s::uuid IS NULL OR turn_id = %s::uuid)""",
            ("wrong" if wrong else "correct", state["tenant_id"], state["ticket_id"], str(drafts[0].get("issue_id", "0")), state.get("turn_revision"), state.get("turn_id"), state.get("turn_id")))
    except (ValueError, KeyError, TypeError):
        return
