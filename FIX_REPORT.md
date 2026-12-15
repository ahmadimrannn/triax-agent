# Triax Agent — Audit Hardening Fix Report

Branch: `fix/audit-hardening`

---

## Phase 0: Baseline and Verify

### (a) `human_review` resume, `claim_proposal_decision`, multi-issue `auto_send`, Gmail/Slack reply building
- **Resume after `interrupt()`:** `backend/graph/nodes/human_review.py:91-97` pauses via LangGraph `interrupt({"ticket_id": ..., "draft_hash": ..., "reasons": ...})`. `backend/graph/graph_executor.py:144-166` (`resume_graph`) resumes via `graph.astream(Command(resume=payload), config, stream_mode="values")` where `payload = {"action": action, "reviewer": reviewer, ...}` (plus `"edited_text"` if provided). In `human_review_node` (`human_review.py:103-129`), `action == "approve"` updates `draft_results` (overwriting `draft_results[0]["draft_text"]` with `edited_text` and setting `draft_results[1:]` to `""`), recomputes `draft_fingerprint`, sets `gate_decision["route"] = "auto_send"`, and returns `Command(goto="auto_send", update=...)`.
- **What `claim_proposal_decision` locks:** `backend/tools/database/proposals.py:78-133` locks **per ticket** (`WHERE ticket_id = %s AND tenant_id = %s AND status = 'drafted'`), updating all drafted proposals on that `ticket_id` at once.
- **Multi-issue `auto_send` and human approval send:** `backend/graph/nodes/auto_send.py:27-31` builds `reply_text` by joining all non-empty `draft_text` strings across `draft_results` with `"\n\n"`. If a human edited and approved, `human_review.py:108-111` replaces `draft_results[0]` with `edited_text` and blanks `draft_results[1:]`.
- **Gmail and Slack reply building:**
  - Gmail (`backend/integrations/gmail/adapter.py:167-197`): builds an `EmailMessage` with `msg.set_content(text)`, sets `To`, `Re: <subject>`, `In-Reply-To`, `References`, and `threadId`, and calls `service.users().messages().send(...)`.
  - Slack (`backend/integrations/slack/adapter.py:131-159`): posts `{"channel": channel_id, "text": text, "thread_ts": ticket.thread_ref}` to `https://slack.com/api/chat.postMessage`.

### (b) Gmail poller read/processed timing and crash behavior
- `backend/integrations/gmail/client.py:19-50` (`fetch_unread_messages`) only calls `messages().list` (`q="is:unread"`) and `messages().get`; it **never** marks emails as read in Gmail.
- `backend/integrations/gmail/poller.py:66-74` deduplicates via `ticket_exists(tenant_id, "gmail", external_id)` against the `tickets` table, and `tickets` is inserted **during** `triage_agent_node` (`backend/graph/nodes/triage_agent_node.py:74`).
- **On crash:** If the graph crashes *before* `write_ticket` (e.g., 429 in triage), no `tickets` row exists so the next poll retries. If the graph crashes *after* `write_ticket` (retrieval, drafting, gate, or send), the `tickets` row exists, so `ticket_exists` returns `True` on the next poll and the email is **silently skipped forever**.

### (c) Why 429s happen with `AsyncLimiter(15, 60)`
- In `backend/config/llm.py:39-61`, `@with_resilience` wraps `rate_limited_ainvoke`, and `async with gemini_limiter:` is **inside** `rate_limited_ainvoke`. Every retry inside `with_resilience` consumes an extra limiter slot.
- `aiolimiter.AsyncLimiter(15, 60)` allows a 15-request burst at `t=0` and does not align with Google's Free Tier per-minute quota window across bursts/retries or multiple processes.
- `Select-String` across `backend/` (excluding `tests/`) confirmed **no other code** calls `.ainvoke(`, `.invoke(`, or `generate_content(` outside `backend/config/llm.py:59`.
- In our 30-sequential-ticket baseline run (`repro_30.json`, 2 LLM calls/ticket), Runs 1–16 (~32 calls + retries over ~185s) hit Google's 15 RPM Free Tier limit, causing Runs 17, 18, and 19 to fail with `429 RESOURCE_EXHAUSTED` (`retryDelay` 47s–57s) because `with_resilience` only waits ~3–6s across 3 attempts.

### (d) Overview counts (245 tickets, 246 waiting for review, 0% auto-send)
- `245 tickets`: `backend/tools/database/token_usage.py:105-108` (`SELECT COUNT(*) FROM tickets WHERE tenant_id = %s`).
- `246 waiting for review`: `frontend/app/dashboard/page.tsx:81` counts `pendingItems.length` from `GET /dashboard/review-queue` (`backend/api/dashboard_routes.py:108-141`), which returns **one row per `proposals` row** (`status = 'drafted'`), not per ticket. A multi-issue ticket creates multiple `proposals` rows, so `246 > 245` (**counting bug**).
- `0% auto-send`: `backend/tools/database/token_usage.py:115-116` counts `outbound_log` rows where `p.decided_by IS NULL`. API-submitted tickets (`/tickets/process`) have `source=None`, so `auto_send_node.py:33` never calls an adapter or writes `outbound_log`, and `shadow` mode suppresses sending. Thus `auto_sent_count` is `0` and `human_review = volume - auto_sent` counts auto-sent API tickets as `human_review` (**counting bug + shadow/API behavior**).

### (e) `sender` and `subject` storage
- `backend/migrations/001`–`014` do **not** define `sender` or `subject` columns on `tickets`.
- `backend/graph/nodes/triage_agent_node.py:74-83` and `backend/tools/database/ticket_actions.py:24` only insert `(body, tenant_id, category, urgency, source, external_id, thread_ref, thread_id)`.
- `backend/api/dashboard_routes.py:110-124` (`get_review_queue`) does not return `sender` or `subject`. They are only held in `AgentState` in memory during execution and **not stored in Postgres**.

---

## Assumptions
- *(Recorded as phases proceed.)*
