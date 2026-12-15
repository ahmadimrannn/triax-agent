# Triax Agent — Audit Hardening Fix Report

Branch: `fix/audit-hardening`

---

## 1. Phase 0: Baseline and Verify

### (a) `human_review` resume, `claim_proposal_decision`, multi-issue `auto_send`, Gmail/Slack reply building
- **Resume after `interrupt()`:** `backend/graph/nodes/human_review.py:91-97` paused via LangGraph `interrupt({"ticket_id": ..., "draft_hash": ..., "reasons": ...})`. `backend/graph/graph_executor.py:144-166` (`resume_graph`) resumed via `graph.astream(Command(resume=payload), config, stream_mode="values")` where `payload = {"action": action, "reviewer": reviewer, ...}` (plus `"edited_text"` if provided). In `human_review_node` (`human_review.py:103-129`), `action == "approve"` updated `draft_results` (overwriting `draft_results[0]["draft_text"]` with `edited_text` and setting `draft_results[1:]` to `""`), recomputed `draft_fingerprint`, set `gate_decision["route"] = "auto_send"`, and returned `Command(goto="auto_send", update=...)`.
- **What `claim_proposal_decision` locked:** `backend/tools/database/proposals.py:78-133` locked **per ticket** (`WHERE ticket_id = %s AND tenant_id = %s AND status = 'drafted'`), updating all drafted proposals on that `ticket_id` at once.
- **Multi-issue `auto_send` and human approval send:** `backend/graph/nodes/auto_send.py:27-31` built `reply_text` by joining all non-empty `draft_text` strings across `draft_results` with `"\n\n"`. If a human edited and approved, `human_review.py:108-111` replaced `draft_results[0]` with `edited_text` and blanked `draft_results[1:]`.
- **Gmail and Slack reply building:**
  - Gmail (`backend/integrations/gmail/adapter.py:167-197`): builds an `EmailMessage` with `msg.set_content(text)`, sets `To`, `Re: <subject>`, `In-Reply-To`, `References`, and `threadId`, and calls `service.users().messages().send(...)`.
  - Slack (`backend/integrations/slack/adapter.py:131-159`): posts `{"channel": channel_id, "text": text, "thread_ts": ticket.thread_ref}` to `https://slack.com/api/chat.postMessage`.

### (b) Gmail poller read/processed timing and crash behavior
- `backend/integrations/gmail/client.py:19-50` (`fetch_unread_messages`) only calls `messages().list` (`q="is:unread"`) and `messages().get`; it **never** marks emails as read in Gmail.
- `backend/integrations/gmail/poller.py:66-74` deduplicates via `ticket_exists(tenant_id, "gmail", external_id)` against the `tickets` table, and `tickets` was inserted **during** `triage_agent_node` (`backend/graph/nodes/triage_agent_node.py:74`).
- **On crash:** If the graph crashed *before* `write_ticket` (e.g., 429 in triage), no `tickets` row existed so the next poll retried. If the graph crashed *after* `write_ticket` (retrieval, drafting, gate, or send), the `tickets` row existed, so `ticket_exists` returned `True` on the next poll and the email was **silently skipped forever**.

### (c) Why 429s happen with `AsyncLimiter(15, 60)`
- In `backend/config/llm.py:39-61`, `@with_resilience` wrapped `rate_limited_ainvoke`, and `async with gemini_limiter:` was **inside** `rate_limited_ainvoke`. Every retry inside `with_resilience` consumed an extra limiter slot.
- `aiolimiter.AsyncLimiter(15, 60)` allows a 15-request burst at `t=0` and does not align with Google's Free Tier per-minute quota window across bursts/retries or multiple processes.
- `Select-String` across `backend/` (excluding `tests/`) confirmed **no other code** calls `.ainvoke(`, `.invoke(`, or `generate_content(` outside `backend/config/llm.py:59`.
- In our 30-sequential-ticket baseline run (`repro_30.json`, 2 LLM calls/ticket), Runs 1–16 (~32 calls + retries over ~185s) hit Google's 15 RPM Free Tier limit, causing Runs 17, 18, and 19 to fail with `429 RESOURCE_EXHAUSTED` (`retryDelay` 47s–57s) because `with_resilience` only waited ~3–6s across 3 attempts.

### (d) Overview counts (245 tickets, 246 waiting for review, 0% auto-send)
- `245 tickets`: `backend/tools/database/token_usage.py:105-108` (`SELECT COUNT(*) FROM tickets WHERE tenant_id = %s`).
- `246 waiting for review`: `frontend/app/dashboard/page.tsx:81` counted `pendingItems.length` from `GET /dashboard/review-queue` (`backend/api/dashboard_routes.py:108-141`), which returned **one row per `proposals` row** (`status = 'drafted'`), not per ticket. A multi-issue ticket created multiple `proposals` rows, so `246 > 245` (**counting bug**).
- `0% auto-send`: `backend/tools/database/token_usage.py:115-116` counted `outbound_log` rows where `p.decided_by IS NULL`. API-submitted tickets (`/tickets/process`) have `source=None`, so `auto_send_node.py:33` never called an adapter or wrote `outbound_log`, and `shadow` mode suppressed sending. Thus `auto_sent_count` was `0` and `human_review = volume - auto_sent` counted auto-sent API tickets as `human_review` (**counting bug + shadow/API behavior**).

### (e) `sender` and `subject` storage
- `backend/migrations/001`–`014` did **not** define `sender` or `subject` columns on `tickets`.
- `backend/graph/nodes/triage_agent_node.py:74-83` and `backend/tools/database/ticket_actions.py:24` only inserted `(body, tenant_id, category, urgency, source, external_id, thread_ref, thread_id)`.
- `backend/api/dashboard_routes.py:110-124` (`get_review_queue`) did not return `sender` or `subject`. They were only held in `AgentState` in memory during execution and **not stored in Postgres**.

---

## 2. Audit Flaws Status

1. **Unauthenticated tenant admin & GDPR delete endpoints (`AUDIT.md` Top 10 #1)**
   - **Status:** Fixed.
   - **Files changed:** `backend/utils/auth.py`, `backend/api/main.py`, `backend/tests/test_route_auth_audit.py`, `backend/tests/test_tenant_isolation.py`, `backend/tests/test_db_pool_concurrency.py`, `backend/tests/e2e_gate_run.py`, `backend/tests/load_test.py`, `backend/tests/debug_citations.py`.
   - **Proof:** `pytest tests/test_route_auth_audit.py tests/test_tenant_isolation.py` (included in full suite: `131 passed`). Enforces `get_current_admin` (403 on cross-tenant `tenant_id`), `require_superadmin` (`X-Superadmin-Key` / 503 if unset), and `get_process_ticket_auth` (`X-Service-Key` or admin).

2. **Gemini Free Tier 15 RPM + short retry causing HTTP 500s & `draft status 'failed'` (`AUDIT.md` Top 10 #2)**
   - **Status:** Fixed (within Free Tier limits; upgrading the API key and setting `GEMINI_RPM` is an external ops step).
   - **Files changed:** `backend/utils/resilience.py`, `backend/config/llm.py`, `backend/config/settings.py`, `backend/graph/nodes/draft_agent_node.py`, `backend/tests/test_failures_and_rate_limits.py`.
   - **Proof:** `pytest tests/test_failures_and_rate_limits.py tests/test_resilience.py` (included in full suite: `131 passed`). Reads Gemini `retryDelay` on 429 (waits if `<= 20s`, stops retrying if `> 20s` so the job queue retries), acquires 1 limiter slot per logical call, and writes a `proposals` row with `status = 'failed'` when drafting fails.

3. **Duplicate email-forward code inside `slack_interactions_webhook` & plaintext `SLACK_BOT_TOKEN` / `TENANT_ID` env fallback (`AUDIT.md` Top 10 #3)**
   - **Status:** Fixed.
   - **Files changed:** `backend/api/main.py`, `backend/integrations/slack/adapter.py`, `backend/tools/database/integrations.py`, `backend/migrations/015_slack_team_id_index.sql`, `backend/tests/test_phases_11_to_14.py`, `backend/tests/test_phases_15_to_18.py`.
   - **Proof:** `test_phase16_slack_interactions_single_use_and_update` and `test_slack_two_tenants_route_by_team_id_and_unknown_ignored` pass (`131 passed` full suite).

4. **Review Queue "Edit draft" disabled & "Reject" discards note; per-ticket instead of per-issue review (`AUDIT.md` Top 10 #4)**
   - **Status:** Fixed.
   - **Files changed:** `backend/migrations/016_per_issue_decisions_and_ticket_fields.sql`, `backend/config/tenant_config.py`, `backend/graph/assembler.py`, `backend/graph/prompts/prompts.py`, `backend/graph/state/state.py`, `backend/graph/gate.py`, `backend/graph/nodes/auto_send.py`, `backend/graph/nodes/human_review.py`, `backend/graph/graph_executor.py`, `backend/tools/database/proposals.py`, `backend/tools/database/ticket_actions.py`, `backend/tools/database/token_usage.py`, `backend/api/dashboard_routes.py`, `frontend/app/dashboard/review/page.tsx`, `frontend/lib/api/types.ts`, `frontend/lib/api/client.ts`, `frontend/lib/api/queries.ts`, `frontend/lib/review-utils.ts`, `backend/tests/test_per_issue_review.py`, `frontend/lib/review-utils.test.ts`.
   - **Proof:** `test_per_issue_review.py` passes in backend suite (`131 passed`); `npm test` passes `4 passed, 0 failed`.

5. **Review Queue hides document titles, similarity scores, sender/subject, un-cited chunks, and clips action bar (`AUDIT.md` Top 10 #5)**
   - **Status:** Fixed.
   - **Files changed:** `backend/migrations/016_per_issue_decisions_and_ticket_fields.sql`, `backend/tools/database/create_proposal.py`, `backend/graph/nodes/triage_agent_node.py`, `backend/graph/nodes/draft_agent_node.py`, `backend/api/dashboard_routes.py`, `frontend/app/dashboard/review/page.tsx`.
   - **Proof:** Backend stores `sender`, `subject`, `retrieved_chunk_ids`, and `retrieved_distances`; `GET /dashboard/review-queue` returns `retrieved_chunks` with `document_title`, `section_label`, and `distance` alongside `threshold`; `npm run typecheck` (0 errors) and `npm run lint` (0 errors). Authenticated UI screenshots are marked `manual check needed` (see Section 4).

6. **Global 15 RPM limiter cap & env configurability (`AUDIT.md` Top 10 #6)**
   - **Status:** Fixed.
   - **Files changed:** `backend/config/settings.py`, `backend/config/llm.py`.
   - **Proof:** `GEMINI_RPM`, `GEMINI_EMBEDDING_RPM`, `GEMINI_EMBEDDING_CONCURRENCY`, and `LLM_MODEL_NAME` are now env-configurable with current values as defaults; per-event-loop `WeakKeyDictionary` limiters avoid cross-loop errors; retries no longer burn extra limiter slots.

7. **11 failing backend tests, concurrency test hang, and missing frontend tests (`AUDIT.md` Top 10 #7)**
   - **Status:** Fixed.
   - **Files changed:** `backend/pyproject.toml`, `backend/run_tests.sh`, `backend/graph/schemas/schemas.py`, `backend/tests/test_graph_gate.py`, `backend/tests/test_phase8_adapter.py`, `backend/tests/test_db_pool_concurrency.py`, `backend/tests/test_embeddings_rate_limit.py`, `backend/tests/test_tier2_tier3.py`, `backend/tests/test_v2_dashboard.py`, `frontend/package.json`, `frontend/tsconfig.json`, `frontend/lib/review-utils.test.ts`.
   - **Proof:** Full backend suite `131 passed, 0 failed`; `npm test` `4 passed, 0 failed`. `live_llm` marker added and skipped by default in `pyproject.toml`.

8. **Mid-graph crashes leave orphaned `tickets` (`status='open'`) with no retry (`AUDIT.md` Top 10 #8)**
   - **Status:** Fixed.
   - **Files changed:** `backend/tools/database/ticket_actions.py`, `backend/graph/graph_executor.py`, `backend/api/main.py`, `backend/integrations/gmail/poller.py`, `backend/worker.py`, `backend/tools/database/token_usage.py`, `frontend/app/dashboard/page.tsx`, `frontend/app/dashboard/tickets/page.tsx`.
   - **Proof:** `test_process_ticket_failure_retries_and_dead_letters` passes (`131 passed` full suite). Failed tickets transition to `failed`, enqueue `process_ticket` jobs (max 3 attempts -> `dead_letter`), `/tickets/process` returns `ticket_id` in 500 JSON errors, and Tickets page has `Failed` and `Needs human reply` filters.

9. **Left sidebar clips bottom `Configure` links; Review Queue fixed `h-[600px]` without mobile stacking (`AUDIT.md` Top 10 #9); Next.js console errors; Overview count bug**
   - **Status:** Fixed.
   - **Files changed:** `frontend/components/dashboard/app-sidebar.tsx`, `frontend/app/dashboard/review/page.tsx`, `frontend/components/ui/button.tsx`, `backend/tools/database/token_usage.py`, `backend/api/dashboard_routes.py`, `frontend/app/dashboard/page.tsx`.
   - **Proof:** `button.tsx` `nativeButton` fix reduced Playwright landing page console errors to `0`; `review-queue` returns 1 row per ticket and `token_usage.py` counts auto-sends/pending reviews accurately; `npm run typecheck && npm run lint && npm test` passes.

10. **Signed Next.js-to-FastAPI proxy replay, CORS `*` in production, `DASHBOARD_AUTH_SECRET` fallbacks, webhook timestamps, unused Redis config (`AUDIT.md` Top 10 #10)**
    - **Status:** Fixed (`EmailForwardAdapter` / `WebhookAdapter` timestamp check is optional when sender supplies `X-Email-Timestamp` / `X-Webhook-Timestamp`, since generic/email-forward senders may not supply a timestamp header unless configured).
    - **Files changed:** `backend/migrations/017_proxy_nonces.sql`, `backend/utils/auth.py`, `frontend/app/api/backend/[...path]/route.ts`, `backend/api/main.py`, `backend/integrations/email_forward/adapter.py`, `backend/integrations/webhook.py`, `backend/tests/test_phase7_hardening.py`, `backend/tests/test_dashboard_auth_isolation.py`. Deleted `backend/config/redis_config/config.py`.
    - **Proof:** `test_phase7_hardening.py` and `test_dashboard_auth_isolation.py` pass (`131 passed` full suite).
    - **Remaining manual/dev scripts left in place:** `backend/tests/e2e_gate_run.py`, `backend/tests/load_test.py`, `backend/tests/debug_citations.py`, `backend/evals/run_eval.py`.

---

## 3. Final Full Test Run Summary

- **Backend (`cd backend; .\.venv\Scripts\python.exe -m pytest -v --tb=short`):**
  - `131 passed, 0 failed, 0 skipped` (tests marked `live_llm` deselected by default via `pyproject.toml` `addopts = "-m 'not live_llm'"`) in `396.06s` (`0:06:36`).
- **Frontend (`cd frontend; npm run typecheck; npm run lint; npm test`):**
  - `npm run typecheck`: `0` errors.
  - `npm run lint`: `0` errors (`3` pre-existing warnings in `data-table.tsx` and `resizable-navbar.tsx`).
  - `npm test`: `4 passed, 0 failed`.

---

## 4. Screenshots (`/audit-screenshots-after`)

- **Authenticated `/dashboard/review` at 1440px and 390px with seeded 3-issue ticket:** **manual check needed** (Neon Auth requires interactive browser login; automated Playwright cannot log in without credentials or an auth bypass, and no auth bypass was added).

---

## 5. Assumptions

- Per-issue draft prompt (`backend/graph/prompts/prompts.py`) was updated to instruct the LLM to omit greetings and sign-offs, and `backend/graph/assembler.py` (`strip_greeting_and_signoff`) also strips common greeting/sign-off lines deterministically before assembling the final multi-issue customer reply.
- In `backend/api/main.py`, when `CORS_ORIGINS` is unset in non-production (`ENVIRONMENT`/`ENV != "production"`), it defaults to `["http://localhost:3000"]` instead of `"*"`.
- For `EmailForwardAdapter` and `WebhookAdapter`, timestamp replay protection (`300s` window) runs whenever `X-Email-Timestamp` or `X-Webhook-Timestamp` is present in the request headers, because third-party email-forwarding / generic webhook senders may not send timestamp headers by default.
- In `frontend/tsconfig.json`, `"allowImportingTsExtensions": true` was enabled (with existing `"noEmit": true`) so `node --test --experimental-strip-types` and `tsc --noEmit` both accept `./review-utils.ts`.

---

## 6. Manual Test Checklist

1. Sign in to the Next.js dashboard via Neon Auth at `http://localhost:3000/dashboard/review`.
2. Verify the left sidebar scrolls cleanly so `Channels` and `Settings` at the bottom are reachable.
3. Submit a ticket with 2–3 distinct issues via `POST /tickets/process` (using `X-Service-Key`).
4. Open `/dashboard/review` at desktop (`1440px`) and mobile (`390px`):
   - Confirm the ticket appears as **1 row** in the left list (with SLA-breached tickets sorted to the top).
   - Confirm sender, subject, full customer message, and per-issue cards are visible, and the action bar is never clipped.
   - Click a citation chip and verify the right-hand **Sources** panel scrolls to and highlights the chunk, showing document title, section label, and distance vs. threshold.
5. On a 2-issue ticket:
   - Try clicking **Approve** on an empty-draft issue -> confirm it is blocked.
   - Click **Edit**, enter a reply, and approve issue 1.
   - Click **Reject** on issue 2, verify a reason is required, submit a reason -> confirm the "Final message to customer" preview updates and sends **one** combined reply only after all issues are decided, and that decisions lock afterward.
6. Verify `/dashboard/tickets` filters (`Needs human reply`, `Failed`) and `/dashboard` overview counts match unique tickets.

---

## 7. Actions Required Outside the Code

1. Set the following environment variables in `.env` / production hosting:
   - `SUPERADMIN_API_KEY`: random high-entropy secret for `POST /tenants`, `GET /tenants`, `DELETE /tenants/{id}`.
   - `SERVICE_API_KEY`: random high-entropy secret for `X-Service-Key` on `POST /tickets/process`.
   - `DASHBOARD_AUTH_SECRET`: dedicated secret (must be identical in `backend/` and `frontend/`, since fallbacks were removed).
   - `CORS_ORIGINS`: explicit origin list (e.g., `https://app.yourdomain.com`) in production (`ENVIRONMENT=production` refuses startup if unset or `*`).
2. Upgrade the Gemini API key to a paid tier and raise `GEMINI_RPM` (and `GEMINI_EMBEDDING_RPM` if needed) in `.env` to match your tier quota.
3. Ensure the background worker (`backend/worker.py`) is running in deployment so failed `process_ticket` jobs are retried with backoff.
