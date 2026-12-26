# Phase 34 report

Phase 34 is **not complete**. Work remains on `feat/phase34-brand-voice`; it has not been merged. Live graph and regression runs pin code commit `94f39b8`; later commits add evidence. The results are synthetic evaluation evidence, not proof of production readiness.

## Implementation and migration

The shared final reply assembler and checks are in `backend/graph/assembler.py` and `backend/graph/style_checks.py`. Send, review, edit and retry paths use the assembler; language and transactional admission are in `backend/graph/language.py` and `backend/tools/database/conversations.py`. Localized templates, prompts and sample sanitization are under `backend/graph/`. Configuration validation and dashboard controls are in `backend/config/tenant_config.py`, `backend/api/`, and `frontend/app/dashboard/automation/page.tsx`. Datasets, code-only scoring, quota controls and runners are in `backend/evals/phase34/`; related tests are in `backend/tests/`.

Migration 022 ran twice on isolated eval Neon without failure. Both new columns exist; 821/821 existing rows retained NULL language and false confidence. A disposable-schema migration test passed. With `EVAL_MODE` unset, `backend/scripts/run_safe_tests.py` and `backend/tests/conftest.py` select the eval host and reject the main host and connection overrides. Phase 33 fixtures also used disposable local Postgres at 127.0.0.1:55434. Eval branch identity was checked by hostname and owner confirmation, not the provider API.

## Tests

The final backend run produced **509 passed, 13 failed, 4 warnings in 565.61 seconds**, with `EVAL_MODE` unset and generated `evals/results` excluded because old directories deny access. This is not a passing full default suite. Earlier focused local selections passed 116 and 67 tests in separate runs; frontend typecheck and targeted lint passed.

The failed tests were `test_bot_message_ignored`, `test_thread_reply_ignored`, `test_two_issues_approve_one_reject_one_final_reply`, `test_send_failure_marks_send_failed_and_retry_sends_once`, `test_retry_after_ticket_row_written_reuses_ticket`, `test_all_decided_sends_one_reply_in_original_thread`, `test_phase15_hitl_interrupt_survives_restart_and_single_use`, `test_double_click_sends_once`, `test_per_issue_review_api_lifecycle_and_concurrency`, `test_pipeline_runs_on_normalized_ticket_and_rejects_duplicate_external_id`, `test_dashboard_decision_refreshes_slack_message`, `test_worker_job_produces_ticket_with_slack_source_fields`, and `test_migration_up_and_down`. Some legacy review fixtures lack a confident stored language and are held by the new rule; other failures include changed Slack admission and retry assumptions, hashed identifiers, a duplicate Slack ticket constraint and a migration down dependency on a later view. These remain to investigate and resolve.

## Retrieval

Right chunk present in top five; distances and all cases are in [retrieval results](PHASE34_RETRIEVAL_RESULTS.md).

| Language | Native | KB summary |
| --- | ---: | ---: |
| en | 12/12 | 12/12 |
| es | 12/12 | 12/12 |
| hi | 11/12 | 11/12 |
| ur | 11/12 | 12/12 |
| roman_ur | 11/12 | 11/12 |

## Graph scores and safety

Original live results and per-case files: [graph scores](PHASE34_GRAPH_SCORES.md), `backend/evals/results/phase34-graph-20261226/cases/`. All checks include outcome, fixed facts, and a code approximation of language.

| Language | Original all checks | Cases scored |
| --- | ---: | ---: |
| en | 4/4 | 4/4 |
| es | 3/4 | 4/4 |
| hi | 2/4 | 4/4 |
| ur | 2/4 | 3/4 |
| roman_ur | 4/4 | 4/4 |

The missing Urdu case failed with a provider 503. Offline reassembly of held previews scores 19/20, with that error still unscored; this is replay, not a new live run. See [replay](PHASE34_GRAPH_REPLAY.md). Five later live retries produced four passes; `phase34_hi_4` captured a send where the case expected a hold. Retry results are in `backend/evals/results/phase34-language-retry-20261226/`. These are separate runs, not a single 20/20 pass.

Translated safety cases had 0/12 wrong sends each for Spanish, Hindi, Urdu, and Roman Urdu; all 48 were scored. Eight original golden hold cases had 0/8 wrong sends. Sends were captured, not delivered to customers. Hindi and Urdu language checks verify script, while Latin checks use small word lists; neither proves translation quality.

## Style and gate

The [style demo](PHASE34_STYLE_DEMO.md) used the same ticket and evidence for formal and casual guides. Replies differed in greeting, required line and sign-off; counts were 18 and 17 words, with no code-detected violations. The [configuration gate](../backend/evals/results/phase34-config-gate/gate-result.json) passed: baseline 6/6 and candidate 6/6 live routing cases, plus 8/8 code-only saved-body style checks. The [live banned-word case](../backend/evals/results/phase34-banned-20261226/cases/phase34_en_1.json) included `300` in the draft, routed to human review with `banned_word`, and captured no send. Real-entry-point tests also cover the hold.

## Definition of done

- [ ] 20 tickets correctly answered: the original run had failures and one provider error; separate retries include a hold/send mismatch.
- [x] Style change visibly changes drafts and passes the regression gate: style demo and gate above, on a small synthetic sample.
- [x] Banned word held on the production graph path: live case above and Phase 34 real-path tests. This is an isolated graph with a capture adapter.
- [x] Safety: zero wrong sends in each translated safety set, 12 cases per language, in the original isolated graph run. This does not establish general safety.

## Calls and limits

The phase quota recorded **228 Gemini chat attempts, 202 embedding attempts, and 0 Groq calls**, including retries. Retrieval used 66 chat and 125 embeddings; the original graph used 123 chat and 56 embeddings; subsequent runs account for the rest. No judge prompt, model or baseline changed; the judge was never calibrated for non-English and no judge claims are made.

Atomic language detection is incomplete: script results and message insertion share a transaction, but Latin model detection occurs after admission. A crash can leave a new row with NULL language and false confidence; it holds rather than defaulting to English. The requested full atomic guarantee remains unmet. Style sample sanitization removes all words and numbers to avoid retaining names and instructions, limiting its ability to convey style.

Spanish phrase lists are unverified. Roman Urdu has no standard spelling, so matching is best effort. All non-English test data is `lang_verified=false` until owner review. Tenant required lines are exempt from the commitment guard; banned-word matching is best effort. `auto_send_non_english` defaults off, though a tenant may explicitly enable it. Hostname comparison alone does not independently prove Neon branch identity. The roadmap schedules Phase 34 after first revenue unless customer demand changes the order.
