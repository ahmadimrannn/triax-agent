# SLACK_PLAN.md

Plan for the Slack fix in `TRIAX_SLACK_SPEC.md`, written after reading the repo code and the live Postgres schema.

Ngrok URL for this dev run:

- `PUBLIC_BASE_URL`: `https://nonstampable-kacey-uncontroversially.ngrok-free.dev`
- Slack OAuth redirect URI: `https://nonstampable-kacey-uncontroversially.ngrok-free.dev/integrations/slack/callback`
- Slack Events Request URL: `https://nonstampable-kacey-uncontroversially.ngrok-free.dev/webhooks/slack/events`
- Slack Interactivity Request URL: `https://nonstampable-kacey-uncontroversially.ngrok-free.dev/webhooks/slack/interactions`
- `DASHBOARD_URL`: `http://localhost:3000/dashboard` (callback redirects to `{DASHBOARD_URL}/settings/integrations`)

Branch: `feat/slack-connect`, cut from the current `main` (`7ce9492`, which already contains merged PR #2 `fix/audit-hardening`; local `main` is 2 README-only commits behind `origin/main`).

## 1. What Slack code already exists

- `backend/integrations/slack/adapter.py`: partial `SlackAdapter` with signature verification, `should_skip_event`, `parse_inbound`, `send_reply` (httpx, env/DB token fallback), `notify` (old JSON Block Kit Approve/Reject message), `update_review_message`.
- `backend/integrations/registry.py`: Slack is registered in `ADAPTER_REGISTRY`.
- `backend/api/main.py`: inline `POST /webhooks/slack/events` (signature check, team lookup, `record_inbound_event`, background `_process_inbound_slack_event`) and inline `POST /webhooks/slack/interactions` (old `approve_proposal` / `reject_proposal`, `claim_proposal_decision`, `resume_graph`).
- `backend/tools/database/integrations.py`: `upsert_integration` (Fernet with `CREDENTIALS_ENCRYPTION_KEY`), `get_integration`, `get_slack_tenant_by_team_id` (active team lookup via `external_account_id` or `metadata.team_id`), `ticket_exists`.
- `backend/migrations/015_slack_team_id_index.sql`: non-unique partial index on active `(provider, external_account_id)`.
- `backend/graph/nodes/human_review.py`: builds a review message and calls `adapter.notify()`; returns LangGraph `interrupt()`.
- `backend/graph/nodes/auto_send.py`: `verify_approval()`, then `adapter.send_reply()`, then `log_outbound_send()`.
- `backend/graph/nodes/triage_agent_node.py` / `backend/tools/database/ticket_actions.py`: writes ticket and issues.
- `backend/graph/assembler.py`, `backend/tools/database/proposals.py`: per-issue decisions, reply assembly, atomic `ticket_send_claims`.
- `backend/worker.py`, `backend/tools/database/jobs.py`: durable jobs, retries, `dead_letter_jobs`.
- Existing tests: 131 collected (default suite). `test_adapter_contract.py` has the AST guard (only `auto_send_node` may call `send_reply`) and adapter contract tests for all 4 adapters. `test_route_auth_audit.py` has the public-route allowlist. `test_tenant_isolation.py` has the static SQL tenant_id audit.
- Frontend: read-only Slack card on `/dashboard/channels` via `useIntegrations()`; BFF proxy at `app/api/backend/[...path]/route.ts` (GET/POST/PUT/DELETE, no PATCH); Settings hub at `app/dashboard/settings/page.tsx`; Review Queue at `app/dashboard/review/page.tsx`; tests use `node --test --experimental-strip-types lib/review-utils.test.ts`.

## 2. What is broken against the spec

- No Slack OAuth connect/callback/disconnect/settings/test-review-channel/status routes; no signed OAuth state, no `oauth_states` table, no Slack token encryption key separation.
- Events endpoint does LLM work in a FastAPI background task instead of only writing a dedupe row + job row in one transaction. No dedupe key `{team_id}:{channel_id}:{message_ts}`, no `slack_message` job type, no 500-on-DB-failure retry contract.
- Event filtering lacks: any-subtype ignore, own `bot_user_id` from integration row, thread reply ignore, DM/MPIM ignore (`channel_type`), review-channel ignore. `should_skip_event` has old support-channel-only logic.
- Interactions handler uses old `approve_proposal`/`reject_proposal`, no channel/approver gating, no per-issue decisions, no reject modal, no ephemeral refusals, no `slack_review_refresh` job.
- No Slack client wrapper module; Slack HTTP calls are scattered in the adapter; no `oauth.v2.access`, `auth.revoke`, `users.info`, `views.open`; no error mapping (`429` Retry-After, `invalid_auth` → `needs_reauth`, `not_in_channel`).
- No review-channel-only Block Kit review message, no `slack_review_messages` table, no source-channel equality refusal, no `post_review_request` capability.
- Auto-send / finalize path does not write the send claim before the Slack call for gate-auto tickets; slack ticket fields (`source_integration_id`, `external_ticket_id`, `external_thread_id`, channel name/sender display name) are not populated.
- No dashboard Integrations page, no Slack card states/banners, no `?slack=...` error handling, no PATCH proxy handler. Review queue does not show Slack source channel/thread hint.
- No Slack tests (L1–L6).

## 3. Repo vs spec mismatches (I trust the repo names, listed per spec section 0)

1. Spec names `api/main.py`, `worker.py`, `graph/gate.py`, `ChannelAdapter` registry, `outbound_log`, migrations 015–017: all exist. `INTEGRATIONS.md`, `FLOW.md`, `DECISIONS.md` do not exist in the repo (repo has `AUDIT.md`, `FIX_REPORT.md`, `docs/`, etc.).
2. `integrations` table uses `provider` (not `type`), `external_account_id`, `access_token_encrypted`, `metadata` JSONB (no `config` column). I will store team name, `bot_user_id`, `review_channel_id`, `approver_slack_user_ids`, `scopes` in `metadata` and scopes in `scopes`.
3. `integrations.status` check currently allows `active`, `revoked`, `error`. Migration 018 widens it to `active`, `disconnected`, `needs_reauth` (keeping old values as allowed values would exceed the spec; I'll replace with the spec values plus existing values? See migration note in report).
4. There is an unconditional unique index `integrations_provider_account_uniq (provider, external_account_id)` created outside the tracked migrations. It conflicts with D1/D2 (workspace can be reconnected to another tenant after disconnect, and only active rows should be unique). Migration 018 drops it and creates partial unique index on `(provider, external_account_id) WHERE status = 'active'`.
5. `tickets.source_resource_id` is a `UUID` FK to `integration_resources(id)`, not a Slack channel id string. I will upsert an `integration_resources` row (`resource_type='slack_channel'`, `provider_resource_id=channel_id`) and store the channel id + name in new `tickets.source_meta` JSONB; spec's "source_resource_id = channel_id" is recorded as implemented via the resource row + `source_meta`.
6. `tickets` already has `source_integration_id`, `external_ticket_id`, `external_thread_id`, `external_id`, `sender`, `subject`, and the unique partial index `tickets_external_unique (source_integration_id, external_ticket_id)`; migration 018 adds `source_meta JSONB` and adds `send_failed` to the status check.
7. `inbound_events` already exists with `tenant_id`, `source`, `idempotency_key`, `payload`, `status`, `attempts`, `last_error` and unique `(tenant_id, source, idempotency_key)`. Migration 018 adds `integration_id UUID` and `dedupe_key TEXT` plus unique index `(integration_id, dedupe_key)`; legacy columns stay filled for compatibility with existing tests/sweep.
8. Slack review config is stored in `integrations.metadata` (spec calls it `config`).
9. Dashboard routes live under `/dashboard/settings/...`; there is no `/settings/integrations` page yet. I create `/dashboard/settings/integrations` and point `DASHBOARD_URL` at `http://localhost:3000/dashboard`.
10. Frontend has no vitest; tests run with `node --test --experimental-strip-types` and one file. I add a Slack state helper + test file and extend the npm test script.
11. `POST /tickets/process` calls `execute_graph` directly; `worker.py` calls `execute_normalized_ticket` which calls `execute_graph`. The Slack worker job uses `execute_normalized_ticket` (the same pipeline function).
12. The BFF proxy has no `PATCH` export; I add one for `PATCH /integrations/slack/settings`.

## 4. What I will add, in build order (section 13)

1. This plan.
2. Config/env validation + Slack sanity helpers + secret encryption helpers + migration 018.
3. Slack client wrapper (`integrations/slack/client.py`) with injectable httpx transport + error mapping, and the rewritten Slack adapter (`integrations/slack/adapter.py`).
4. Slack connect flow router (`api/slack_routes.py`): connect, callback, disconnect, settings, test-review-channel, status + L1 tests (`tests/test_slack_connect.py`).
5. Dashboard `/dashboard/settings/integrations` Slack card + banners + PATCH proxy + Slack utils tests.
6. Events endpoint in Slack router (signature, filters, dedupe row + job row in one transaction) + L2 event tests (`tests/test_slack_events.py`).
7. Worker `slack_message` job (display name lookup, Slack ticket building fields, pipeline, auto-send through Slack adapter) + L2/L6 tests.
8. Review message post (Block Kit, `slack_review_messages`, `post_review_request` refusal) + dashboard source display + L3 tests (`tests/test_slack_review.py`).
9. Interactions (approve, reject modal, view_submission, shared decision/finalize service, `slack_review_refresh` job, dashboard decide enqueue) + L4 tests (`tests/test_slack_interactions.py`).
10. Two-issue and hold end-to-end tests (`tests/test_slack_finalize_and_hold.py`) for L5/L6.
11. Failure handling (429 requeue without attempt burn, needs_reauth dropping, send_failed, channel error warning) + security guard tests + route-auth allowlist updates.
12. Full suite + frontend checks + `SLACK_REPORT.md`.

Needs Ahmad live run (marked in the report): real Slack OAuth install, real workspace events, real Slack buttons/modals, real thread reply, real two-issue test, real hold check.
