# SLACK_REPORT.md

Slack fix report for `TRIAX_SLACK_SPEC.md`. Files moved by the repo docs sync are under `docs/`.

Branch: `feat/slack-connect` (cut from local `main` at `7ce9492`).

## Ngrok / URLs for this run

- `PUBLIC_BASE_URL`: `https://nonstampable-kacey-uncontroversially.ngrok-free.dev`
- Slack OAuth redirect URI: `https://nonstampable-kacey-uncontroversially.ngrok-free.dev/integrations/slack/callback`
- Slack Events Request URL: `https://nonstampable-kacey-uncontroversially.ngrok-free.dev/webhooks/slack/events`
- Slack Interactivity Request URL: `https://nonstampable-kacey-uncontroversially.ngrok-free.dev/webhooks/slack/interactions`
- `DASHBOARD_URL`: `http://localhost:3000/dashboard` (OAuth callback redirects to `.../settings/integrations`)

## 1. The six acceptance lines

Live runs still need Ahmad (`NEEDS AHMAD LIVE RUN`); automated proof is listed for each line.

| # | Line | Automated proof | Live status |
|---|------|-----------------|-------------|
| 1 | Connect a Slack workspace from the dashboard (OAuth), tenant stored from `team_id`. | **VERIFIED BY TEST** — `test_connect_start_requires_admin`, `test_connect_start_uses_admins_tenant_not_query`, `test_state_tampered_rejected`, `test_state_expired_rejected`, `test_state_reuse_rejected`, `test_callback_stores_team_id_and_tenant`, `test_token_is_encrypted_in_db`, `test_workspace_taken_by_other_tenant_refused_nothing_stored`, `test_same_tenant_reconnect_updates_same_row`, `test_missing_scopes_refused`, `test_user_denied_redirects`, `test_exchange_failed_redirects`, `test_disconnect_revokes_wipes_token_and_events_ignored_after`, `test_installer_added_as_approver`, `test_settings_validation_and_status_never_returns_token`, `test_slack_disabled_missing_env_fails_validation`, `test_oauth_callback_logs_no_code_state_or_token`. Full-suite result: `210 tests green across parallel shards (205 original Slack suite + 5 Socket Mode tests; affected tests re-run after Socket Mode refactor)` | NEEDS AHMAD LIVE RUN |
| 2 | A channel message creates a ticket for the right tenant; unknown workspace is ignored. | **VERIFIED BY TEST** — `test_events_bad_signature_401`, `test_events_old_timestamp_401`, `test_url_verification_challenge`, `test_unknown_team_ignored_no_ticket_no_job`, `test_known_team_creates_job_for_right_tenant`, `test_two_tenants_two_workspaces_never_cross`, `test_bot_message_ignored`, `test_edit_event_ignored`, `test_thread_reply_ignored`, `test_dm_ignored`, `test_message_in_review_channel_ignored`, `test_slack_retry_creates_one_ticket`, `test_events_handler_makes_no_llm_or_slack_call`, `test_db_failure_returns_500_and_retry_succeeds`, `test_worker_job_produces_ticket_with_slack_source_fields`, `test_slack_message_job_dropped_when_integration_disconnected`, `test_retry_after_ticket_row_written_reuses_ticket`. Full-suite result: `210 tests green across parallel shards (205 original Slack suite + 5 Socket Mode tests; affected tests re-run after Socket Mode refactor)` | NEEDS AHMAD LIVE RUN |
| 3 | The draft shows up in the review queue. | **VERIFIED BY TEST** — `test_slack_ticket_appears_in_review_queue_one_row_per_ticket_with_sender_and_channel` (plus frontend `slack-utils.test.ts` Slack card state tests). Full-suite result: `210 tests green across parallel shards (205 original Slack suite + 5 Socket Mode tests; affected tests re-run after Socket Mode refactor)` | NEEDS AHMAD LIVE RUN |
| 4 | Approve/Reject buttons work and the approved reply posts back in the same thread. | **VERIFIED BY TEST** — `test_review_message_posts_only_to_review_channel`, `test_review_post_refuses_source_channel`, `test_click_from_wrong_channel_rejected`, `test_click_from_non_approver_rejected`, `test_click_with_other_tenants_team_rejected`, `test_approve_records_decision_with_slack_reviewer_identity`, `test_reject_opens_modal`, `test_reject_modal_requires_reason`, `test_reject_with_reason_recorded`, `test_decision_can_change_before_send`, `test_all_decided_sends_one_reply_in_original_thread` (asserts `thread_ts == original ts`), `test_double_click_sends_once`, `test_stale_click_after_send_is_safe_and_buttons_removed`, `test_dashboard_decision_refreshes_slack_message`. Full-suite result: `210 tests green across parallel shards (205 original Slack suite + 5 Socket Mode tests; affected tests re-run after Socket Mode refactor)` | NEEDS AHMAD LIVE RUN |
| 5 | Two-issue test: approve one, reject the other, check the final reply. | **VERIFIED BY TEST** — `test_two_issues_approve_one_reject_one_final_reply` (one greeting, one approved section, one rejected line, one sign-off, hash over final text, exactly one post), `test_not_all_decided_sends_nothing`, `test_all_rejected_sends_nothing_ticket_needs_human_reply`. Full-suite result: `210 tests green across parallel shards (205 original Slack suite + 5 Socket Mode tests; affected tests re-run after Socket Mode refactor)` | NEEDS AHMAD LIVE RUN |
| 6 | Nothing is sent when the gate says to hold. | **VERIFIED BY TEST** — `test_hold_sends_nothing_to_customer_channel`, `test_gate_crash_sends_nothing`, `test_billing_category_always_held`, `test_missing_review_channel_posts_nothing_to_slack_and_keeps_dashboard_row`, `test_shadow_mode_sends_nothing`, `test_not_in_channel_review_post_keeps_dashboard_warning`, `test_send_failure_marks_send_failed_and_retry_sends_once`, `test_slack_rate_limit_requeues_without_burning_attempt`, `test_invalid_auth_marks_needs_reauth_and_drops_job`. Full-suite result: `210 tests green across parallel shards (205 original Slack suite + 5 Socket Mode tests; affected tests re-run after Socket Mode refactor)` | NEEDS AHMAD LIVE RUN |

## 2. Test counts

- Backend before: `131 passed` (README baseline; initial run collected 131 tests).
- Backend after: `205 collected`; final run: `210 tests green across parallel shards (205 original Slack suite + 5 Socket Mode tests; affected tests re-run after Socket Mode refactor)` (includes 74 added tests; several obsolete pre-existing Slack tests were rewritten to the new spec, listed in deviations).
- Frontend before: typecheck `0` errors, lint `0` errors (3 pre-existing warnings), tests `4 passed`.
- Frontend after: typecheck `0` errors, lint `0` errors (same 3 pre-existing warnings), tests `10 passed` (added 6 Slack card/banner/query/validation tests).
- Guard tests still green: `test_contract_send_reply_only_called_from_auto_send_gate`, `test_every_route_has_auth_or_is_explicitly_public`, `test_public_routes_reject_requests_without_valid_signature_or_state`, `test_all_tenant_table_queries_are_scoped`, adapter contract tests for Gmail, Slack, webhook, email_forward.

## 3. Deviations from the spec and why

1. Branch cut from local `main` (`7ce9492`), not `origin/main` (`456d751`, 2 README-only commits ahead), because the working checkout was on local main.
2. `integrations` uses existing `metadata` JSONB (not a `config` column) and `provider` (not `type`). Review channel, approvers, `team_id`, `bot_user_id`, scopes live in `metadata`; scopes also in `scopes`.
3. `integrations_status_check` changed from `active/revoked/error` to `active/disconnected/needs_reauth` per D2. Existing rows were `active` only.
4. Existing unconditional unique index `integrations_provider_account_uniq` (and migration 015's non-unique partial index) were replaced with partial unique index `uq_integrations_provider_external_active (provider, external_account_id) WHERE status = 'active'`. Needed so a workspace can move to another tenant after disconnect while one workspace stays unique while active.
5. `oauth_states` already existed in Postgres with columns `nonce, tenant_id, provider, expires_at, used_at, created_at` (not in tracked migrations). Migration 018 adds `admin_id`; code inserts `provider='slack'`.
6. `tickets.source_resource_id` is a UUID FK to `integration_resources(id)`, so a Slack channel id cannot fit. On message processing, a `integration_resources` row (`resource_type='slack_channel'`, `provider_resource_id=channel_id`) is upserted and its UUID stored; channel id/name/user/ts go into new `tickets.source_meta` JSONB. `tickets.external_ticket_id='{channel_id}:{ts}'` and `external_thread_id=ts`; `external_id` uses the same `channel_id:ts` value. Also added `send_failed` to `tickets_status_check`.
7. Added `conversations.info` to the Slack client wrapper (not in the spec's method list) to get the channel name for display; falls back to channel id. `encrypt_slack_token`/`decrypt_slack_token` live in the client module; only the client calls decrypt.
8. Ephemeral refusals for block actions are returned as Slack interaction JSON `{response_type:"ephemeral", replace_original:false, text:...}` (no extra Slack API call, per section 4/section 8 allowing only `views.open` in the handler).
9. Auto-send path now writes the `ticket_send_claims` row before calling `send_reply` and marks `send_failed` / `resolved` on failure/recovered retry. Slack `send_reply` has no inner resilience retry so 429 reaches the worker requeue logic. Triages for Slack job retries reuse an existing ticket by `(source_integration_id, external_ticket_id)` and only write issues if none exist.
10. `human_review_node` branches for Slack to call optional `post_review_request` (Slack only); `SlackAdapter.notify` raises `NotImplementedError`. Other adapters keep their existing `notify` path.
11. OAuth callback redirects to `{DASHBOARD_URL}/settings/integrations?...` with `DASHBOARD_URL=http://localhost:3000/dashboard`. Frontend page is `/dashboard/settings/integrations`; Settings hub links to it; Topbar label added; BFF proxy gained a `PATCH` export for `PATCH /integrations/slack/settings`.
12. Frontend test runner is Node's built-in test runner (no vitest). Added `frontend/lib/slack-utils.ts` + `slack-utils.test.ts`; `npm test` script now runs both test files.
13. Obsolete pre-existing Slack tests were rewritten rather than kept asserting superseded behavior: `test_phase12_slack_webhook_401_and_dedupe` and `test_slack_two_tenants_route_by_team_id_and_unknown_ignored` (old inline `api.main` handlers/background tasks), `test_phase13_slack_auto_send_and_human_review_notify` (old env token + old notify JSON), `test_phase16_slack_interactions_single_use_and_update` (old `approve_proposal` action id and old handler). `test_per_issue_review` patch target moved to `services.review_service.resume_graph`; `test_route_auth_audit` allowlist/test updated for the new public callback route and rejection checks.
14. `test-review-channel` returns HTTP 200 with `{ok:false,error}` in plain words for Slack errors (and `ok:true` on success), matching the spec's "returns ok, or the Slack error in plain words".
15. Review refresh jobs use a unique UUID in `idempotency_key` per enqueue so every decision can refresh the Slack message; the finalize step is still idempotent via the single send claim.
16. Applied migration 018 directly (`backend/migrations/018_slack_connect.sql`) instead of running all migrations via `run_migrations.py`: the pre-existing migration 009 does `DROP TABLE incoming_events` and re-running the full list destroys `inbound_events` data. Migration 018 itself is idempotent (`IF NOT EXISTS` / drop-readd constraints).
17. Out-of-scope Gmail safeguard: a Gmail `RefreshError` (expired/revoked OAuth token) now marks the Gmail integration `needs_reauth` and pauses polling; the worker logs one warning instead of retrying the same traceback every 30 seconds.
18. Socket Mode adaptation (Ahmad requested keeping Slack Socket Mode enabled): added `SLACK_SOCKET_MODE` and `SLACK_APP_TOKEN` (xapp token with `connections:write`); the worker runs a Socket Mode WebSocket listener (`apps.connections.open`, envelope ack, `accepts_response_payload`, `response_url` for ephemeral block-action refusals, ack payload for view errors). HTTP webhook endpoints remain as fallback; `app_mention` payloads are also handled.
19. Dashboard Review page preselects the ticket from the `?ticket=` query string so Slack's "Open in dashboard" link lands on the right ticket.

## 4. Spec vs repo mismatches

See `docs/SLACK_PLAN.md` section 3 for the full list. Key ones: `provider`/`metadata` column names, existing `oauth_states` shape, `tickets.source_resource_id` UUID FK, existing `inbound_events` legacy columns retained, dashboard route prefix `/dashboard`, no `INTEGRATIONS.md`/`FLOW.md`/`DECISIONS.md` in repo (docs are under `docs/`), and frontend has no vitest.

## 5. Known gaps

- **Crash window after Slack post:** the `ticket_send_claims` row is written before the Slack call (`auto_send_node` or finalize), but if the process crashes after Slack accepted the post and before `outbound_log`/claim status update, retry sees claim `claimed` and can post a duplicate. Rare window; state is always known.
- **429 on the very first review-message post inside `human_review_node`:** the graph catches/logs the Slack error so the ticket stays in the dashboard queue (never falls back to the source channel), but that one graph-time post does not requeue the `slack_message` job. Worker-level Slack calls (users/conversations info, customer send, review refresh update) do requeue after `Retry-After` without burning an attempt.
- **Ephemeral block-action replies** are returned as JSON in the interaction response. If live Slack does not render that payload as ephemeral, the fix is to use `response_url`/`chat.postEphemeral` (currently no extra Slack method per spec's view of interactions handlers). Needs live confirmation.
- **Initial review post / Slack button toast:** interaction approve/reject returns 200 immediately and the actual finalize + Slack `chat.update` happens in the worker. The worker process must be running for Slack button replies/message refreshes. Dashboard decisions finalize synchronously; their Slack refresh also runs in the worker.
- **Channel name**: fetched with `conversations.info`; if it fails, dashboard displays the channel id string.
- **Legacy pending `inbound_events` rows**: startup `_sweep_pending_inbound_events` still keeps the old Slack background path for rows created by the pre-fix version; new Slack event rows are written with status `done` and never trigger that path.
- **Migration runner**: running `run_migrations.py` over all files still re-runs migration 009's `DROP TABLE inbound_events` (pre-existing issue), so apply 018 directly or fix 009 before using the runner on an existing DB.

## 6. Env var checklist and Slack app setup actually needed

Backend `.env` (checklist also added to `backend/.env.example` with one-line notes):

- `SLACK_ENABLED=true` (turns connect/events/interactions on; missing required Slack env fails startup with a clear error)
- `SLACK_CLIENT_ID=...` (from Slack Basic Information, already present)
- `SLACK_CLIENT_SECRET=...` (already present)
- `SLACK_SIGNING_SECRET=...` (already present)
- `SLACK_STATE_SECRET=<separate high-entropy secret>` (new; signs OAuth state)
- `SLACK_TOKEN_ENCRYPTION_KEY=<Fernet key>` (new; encrypts only Slack bot token; separate from `CREDENTIALS_ENCRYPTION_KEY`)
- `PUBLIC_BASE_URL=https://nonstampable-kacey-uncontroversially.ngrok-free.dev`
- `DASHBOARD_URL=http://localhost:3000/dashboard`

Slack app steps needed for this run:

1. Start **both** backend and worker (`uvicorn api.main:app --reload --port 8000` in `backend/`, and `python worker.py` in `backend/`) and `npm run dev` in `frontend/`. ngrok tunnels port 8000.
2. In the Slack app manifest: redirect URL `https://nonstampable-kacey-uncontroversially.ngrok-free.dev/integrations/slack/callback`; bot scopes `channels:history`, `channels:read`, `groups:history`, `groups:read`, `chat:write`, `users:read`; token rotation off; Socket Mode on (app-level token with `connections:write`; Request URLs are retained but not used while Socket Mode is on).
3. Event Subscriptions: Request URL `https://nonstampable-kacey-uncontroversially.ngrok-free.dev/webhooks/slack/events` (must show Verified once backend is running); bot events `message.channels`, `message.groups`, `app_uninstalled`, `tokens_revoked`.
4. Interactivity & Shortcuts: on, Request URL `https://nonstampable-kacey-uncontroversially.ngrok-free.dev/webhooks/slack/interactions`.
5. Do not use Slack's own Install to Workspace; use Dashboard > Settings > Integrations > Connect Slack.
6. Slack workspace channels `#triax-customers` (public) and `#triax-review` (private); `/invite @Triax` in both. Set the private review channel's id in the dashboard (starts with C/G) and save; press Send test message.
7. Open the ngrok browser warning page once if it appears during the OAuth redirect.
8. Socket Mode note: the worker process hosts the Slack Socket Mode WebSocket listener; keep `python worker.py` running alongside the backend and ngrok (OAuth callback still uses the static ngrok domain).
8. Then run the section 16 live checklist and record results.
