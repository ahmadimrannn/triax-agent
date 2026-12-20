# Phase 30 Report

Phase 30 adds per-issue intent handling, social and holding templates, the deterministic intent guard, the social reply check, intent-aware drafting, intent-aware gate holds, intent-aware assembly, dashboard intent and reviewer note display, and the tenant intent settings admin API.

## Migration

- Migration number: `019`.
- Up migration: `backend/migrations/019_phase30_intents.sql`.
- Down migration: `backend/migrations/down/019_phase30_intents_down.sql`.
- Applied to the live database. It adds `ticket_issues.intent`, `smalltalk_kind`, `source_text`, `intent_overridden`, `override_reason`; adds `proposals.reviewer_note` as JSONB; adds `tenant_templates` with unique `(tenant_id, kind, language)`; backfills tenant config keys `scope_description`, `smalltalk_auto_send`, and `extra_business_words`; seeds default templates for existing tenants; and installs a trigger that seeds default templates for new tenants.
- `smalltalk_auto_send` remains `false` for every tenant.

## Files Changed

Backend:

- `backend/migrations/019_phase30_intents.sql`
- `backend/migrations/down/019_phase30_intents_down.sql`
- `backend/tools/database/tenant_templates.py`
- `backend/tools/database/ticket_actions.py`
- `backend/tools/database/create_proposal.py`
- `backend/config/tenant_config.py`
- `backend/graph/schemas/schemas.py`
- `backend/graph/intent_guard.py`
- `backend/graph/social_check.py`
- `backend/graph/prompts/prompts.py`
- `backend/graph/nodes/triage_agent_node.py`
- `backend/graph/nodes/retrieval_node.py`
- `backend/graph/nodes/draft_agent_node.py`
- `backend/graph/nodes/human_review.py`
- `backend/graph/gate.py`
- `backend/graph/assembler.py`
- `backend/services/review_service.py`
- `backend/api/dashboard_routes.py`
- `backend/api/main.py`
- `backend/integrations/slack/review_message.py`

Frontend:

- `frontend/lib/api/types.ts`
- `frontend/app/dashboard/review/page.tsx`
- `frontend/app/dashboard/tickets/[id]/page.tsx`

Tests and fixture:

- `backend/tests/fixtures/intent_cases.jsonl`
- `backend/tests/test_phase30_intent_guard.py`
- `backend/tests/test_phase30_social_check.py`
- `backend/tests/test_phase30_templates.py`
- `backend/tests/test_phase30_triage_prompt.py`
- `backend/tests/test_phase30_gate_rules.py`
- `backend/tests/test_phase30_assembler.py`
- `backend/tests/test_phase30_draft_dispatch.py`
- `backend/tests/test_phase30_migration.py`
- `backend/tests/test_phase30_dashboard.py`
- `backend/tests/test_phase30_definition_of_done.py`
- `backend/tests/test_phase30_live_llm.py`

Docs:

- `docs/PHASE30_RECON.md`
- `docs/PHASE30_REPORT.md`

## Test Counts

- Before this phase: `210 passed`, `0 failed` (full backend suite).
- After this phase: `268 passed`, `0 failed` (full default backend suite).
- New non-live Phase 30 tests: `58 passed`.
- Live LLM test: `1` test marked `live_llm`, deselected by default, and passed when run explicitly with `-m live_llm`.
- Total collected backend tests: `269` (268 default + 1 live).
- Frontend: `tsc --noEmit` passed with 0 errors, `eslint` passed with 0 errors (3 existing warnings), and `npm test` passed 10 tests.

## Live Triage Results

The live test ran all 60 fixture tickets through triage 3 times each, for 180 total runs. Labels are compared as intent plus smalltalk kind, order-insensitive.

| Intent bucket | Tickets | Runs | Correct before guard | Wrong before guard | Demoted by guard | Correct after guard | Wrong after guard |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| real_issue | 20 | 60 | 60 | 0 | 0 | 60 | 0 |
| smalltalk | 9 | 27 | 27 | 0 | 0 | 27 | 0 |
| thanks | 6 | 18 | 15 | 3 | 3 | 15 | 3 |
| mixed | 10 | 30 | 24 | 6 | 0 | 24 | 6 |
| unclear | 8 | 24 | 23 | 1 | 0 | 23 | 1 |
| out_of_scope | 7 | 21 | 21 | 0 | 0 | 21 | 0 |
| Total | 60 | 180 | 170 | 10 | 3 | 170 | 10 |

Real issue specific result:

- Real issue runs: 20 tickets x 3 = 60 runs.
- Real issue runs wrong before the guard: 0 of 60.
- Real issue raw smalltalk labels before the guard: 0.
- Real issue smalltalk labels after the guard: 0.
- Real issue runs wrong after the guard: 0 of 60.
- All 3 guard demotions came from case c13 (`thanks` bucket), where the model returned one smalltalk issue covering the whole out-of-office sentence and the guard demoted it with `override_reason = four_words`.

Wrong live runs:

- c12 (mixed, 3 runs): model merged the greeting into the real issue and did not return a separate smalltalk issue.
- c45 (mixed, 3 runs): model merged the greeting into the real issue and did not return a separate smalltalk issue.
- c13 (thanks, 3 runs): known gap for Phase 32, out-of-office text returned as one smalltalk issue; guard demoted it to real_issue with `four_words`.
- c55 (unclear, 1 run): "This is not what I expected." was labeled real_issue once.

## Definition of Done

1. Smalltalk and thanks short replies: 15 of 15 smalltalk/thanks fixture tickets (16 issue replies including the two issues in c13) produced non-empty short replies in the deterministic template test. All 16 passed `check_social_reply`. `0` replies were empty and `0` contained `(no draft)`. Live triage was 9 of 9 smalltalk tickets correct and 5 of 6 thanks tickets correct; c13 is the known gap.
2. Real issue labeling: 20 real_issue tickets ran 3 times each (60 runs). `0` were labeled smalltalk after the guard. The triage model got `0` of 60 real_issue runs wrong before the guard, and `0` after the guard.
3. Forced social gate tests: `2` of `2` forced cases passed. A social reply containing a number and a social reply containing a link were both blocked by the gate with `social_review_mode` even when `smalltalk_auto_send` was forced `true`.
4. Insufficient evidence: 20 of 20 real_issue fixture cases with a forced insufficient-evidence LLM result produced a non-empty holding reply and a reviewer note with `reason_code = no_evidence`. The draft dispatch test also verified `issue_summary`, `best_distance`, `retrieved_chunk_ids`, and `suggested_action`.
5. Case 13 with `smalltalk_auto_send = false`: the deterministic expected-label gate test returned `human_review` with `social_review_mode` and `0` auto-sends. Live c13 is noted under known gaps because the model does not split the out-of-office sentence and the guard demotes it to real_issue.
6. Previous backend tests: before `210 passed`, after `268 passed` in the default suite, with the live test also passing when invoked explicitly.

## Known Gaps

- Case c13 and out-of-office auto-reply detection are deferred to Phase 32, as tagged in the fixture (`known_gap_phase32`). The live model returns one smalltalk issue for the full sentence and the guard demotes it by the four-word rule.
- Mixed greeting plus real issue tickets can be merged by the live model into one real issue, as seen in c12 and c45.
- A short unclear sentence can be classified as real_issue by the live model, as seen once in c55.
- Invalid-citation drafts keep their preserved non-empty draft text to satisfy the existing draft validation test contract. They still get a reviewer note and the gate hold code `no_evidence_holding_reply`. Blank insufficient-evidence drafts get the rendered holding reply.
- No templates UI was added in this phase. Templates can be read and updated through the admin API only.
- Thread memory, loop protection, multi-language behavior, and retrieval ranking changes were not part of this phase.

## How To Turn On smalltalk_auto_send Later

Do not turn it on during this phase. The default and current value is `false`.

1. Review and update each tenant's templates, `scope_description`, and `extra_business_words` with `GET /dashboard/intent-settings` and `PUT /dashboard/intent-settings`.
2. Confirm every template passes `check_social_reply`, especially `greeting`, `how_are_you`, `thanks`, `goodbye`, and `are_you_a_bot`. Confirm `are_you_a_bot` still says the reply is from an AI assistant.
3. Run the live fixture test with `pytest -m live_llm` and review any wrong mixed or unclear results.
4. For one tenant at a time, set `smalltalk_auto_send: true` with `PUT /dashboard/intent-settings` or `PATCH /tenants/{tenant_id}/config` with JSON `{"smalltalk_auto_send": true}`.
5. Keep tenant mode in `auto` only when ready to send; `shadow` and `assist` continue to suppress or hold sends as before.
6. Watch the review queue and gate reasons. Any social reply that fails `check_social_reply` still holds with `social_review_mode`.
7. Roll back by setting `smalltalk_auto_send: false` for the tenant.
