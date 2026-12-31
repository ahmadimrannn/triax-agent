"""Resume a pinned procedure only from its authoritative action outcomes."""

from langgraph.types import interrupt

from graph.nodes.procedure_node import _reply
from procedures.runtime import drive_run
from procedures.storage import queue_question
from tools import db_pool


async def _followup_turn(state, actions, issues):
    """Fence the original turn and create a replay-safe outbound follow-up turn."""
    tenant_id, ticket_id = state["tenant_id"], state["ticket_id"]
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute("""SELECT t.active_turn_id, t.customer_id, t.identity_level, t.identity_source,
            v.revision, v.status FROM tickets t LEFT JOIN conversation_turns v ON v.id = t.active_turn_id
            WHERE t.tenant_id = %s AND t.id = %s FOR UPDATE OF t""", (tenant_id, ticket_id))
        ticket = await cur.fetchone()
        if not ticket:
            raise ValueError("Ticket no longer exists")
        ids = [row["id"] for row in actions]
        await cur.execute("""SELECT turn_id FROM action_followup_turns WHERE tenant_id = %s AND action_id = ANY(%s)
            ORDER BY action_id""", (tenant_id, ids))
        existing = await cur.fetchall()
        if existing:
            turns = {str(item["turn_id"]) for item in existing}
            if len(existing) != len(ids) or len(turns) != 1 or str(ticket["active_turn_id"]) not in turns:
                raise ValueError("Action follow-up is no longer current")
            await cur.execute("SELECT id, revision FROM conversation_turns WHERE id = %s AND ticket_id = %s",
                              (existing[0]["turn_id"], ticket_id))
            return await cur.fetchone()
        if (str(ticket["active_turn_id"] or "") != str(state.get("turn_id") or "")
                or ticket["revision"] != state.get("turn_revision")
                or str(ticket["customer_id"] or "") != str(state.get("customer_id") or "")
                or ticket["identity_level"] != "verified" or ticket["identity_source"] != state.get("identity_source")
                or ticket["status"] not in {"open", "resolved", "needs_human_reply"}):
            raise ValueError("The customer conversation changed before the action follow-up")
        await cur.execute("""INSERT INTO conversation_turns (ticket_id, checkpoint_thread_id, status, admission)
            VALUES (%s,%s,'open','{}'::jsonb) RETURNING id, revision""", (ticket_id, state["thread_id"]))
        turn = await cur.fetchone()
        await cur.execute("UPDATE tickets SET active_turn_id = %s, status = 'open', resolved_at = NULL WHERE tenant_id = %s AND id = %s",
                          (turn["id"], tenant_id, ticket_id))
        for index, issue in enumerate(issues):
            await cur.execute("""INSERT INTO ticket_issues (ticket_id, category, urgency, summary, intent,
                smalltalk_kind, source_text, intent_overridden, override_reason, turn_id, turn_revision, issue_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (ticket_id, issue["category"], issue["urgency"], issue["summary"], issue.get("intent", "real_issue"),
                 issue.get("smalltalk_kind"), issue.get("source_text"), bool(issue.get("intent_overridden")),
                 issue.get("override_reason"), turn["id"], turn["revision"], str(index)))
        for action in actions:
            await cur.execute("INSERT INTO action_followup_turns (tenant_id, action_id, ticket_id, turn_id) VALUES (%s,%s,%s,%s)",
                              (tenant_id, action["id"], ticket_id, turn["id"]))
        return turn


async def action_wait_node(state):
    pending = {str(key): value for key, value in (state.get("procedure_results") or {}).items()
               if value.get("status") == "waiting_approval" and value.get("run_id")}
    if not pending:
        return {}
    run_ids = [value["run_id"] for value in pending.values()]
    while True:
        rows = await db_pool.fetch_all("""SELECT DISTINCT ON (run_id) id, run_id, status FROM action_proposals
            WHERE tenant_id = %s AND ticket_id = %s AND run_id = ANY(%s::uuid[])
            ORDER BY run_id, created_at DESC, id DESC""", (state["tenant_id"], state["ticket_id"], run_ids))
        if len(rows) != len(run_ids):
            raise ValueError("Action proposals are unavailable")
        waiting = {"proposed", "approved", "executing", "needs_check"}
        if not any(row["status"] in waiting for row in rows):
            break
        interrupt({"kind": "action_wait", "action_ids": [str(row["id"]) for row in rows]})
    originals = state.get("issues") or []
    selected = sorted((int(index), item) for index, item in pending.items() if index.isdigit() and int(index) < len(originals))
    if len(selected) != len(pending):
        raise ValueError("Action issue no longer exists")
    include_other_issues = not (state.get("tenant_config") or {}).get("action_holding_message_enabled", True)
    selected_indices = list(range(len(originals))) if include_other_issues else [index for index, _ in selected]
    issues = [originals[index] for index in selected_indices]
    turn = await _followup_turn(state, rows, issues)
    next_state = {**state, "turn_id": turn["id"], "turn_revision": turn["revision"]}
    results = {}
    question_selected = False
    for new_index, old_index in enumerate(selected_indices):
        item = pending.get(str(old_index))
        if not item:
            prior = (state.get("procedure_results") or {}).get(str(old_index))
            if prior:
                results[str(new_index)] = prior
            continue
        result = await drive_run(next_state, item["run_id"])
        text = await _reply(result)
        if result["status"] == "waiting_customer":
            if question_selected:
                await queue_question(state["tenant_id"], item["run_id"], next_state)
                result["status"] = "queued_customer"
                text = "We are also looking into your other request."
            else:
                question_selected = True
        results[str(new_index)] = {"run_id": item["run_id"], "status": result["status"], "text": text,
                                   **({"question_text": text} if result["status"] == "waiting_customer" else {})}
    return {"turn_id": turn["id"], "turn_revision": turn["revision"], "issues": issues,
            "procedure_results": results, "action_followup": True, "outbound_sent": False,
            "final_reply_text": None, "final_ticket_status": None, "gate_decision": {},
            "human_review_reason": "", "pending_question": None, "required_field": None,
            "clarification_field": None, "answers_pending_question": False}
