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


# Session C — December 26, 2026

Phase 34 remains **unmet**; no merge was made. This section supersedes earlier status where results differ. Session C used 78 Gemini chat attempts, 32 embedding attempts, and 0 Groq calls, including provider retries. The daily quota file then contained 408/500 chat and 234/500 embeddings for December 26 UTC; its configured reset is December 27 at 00:00 UTC. The judge prompt, model and baseline were unchanged.

## Hindi trial and send boundaries

The prior `phase34_hi_4` captured-send record detected `hi` confidently, had `auto_send_non_english=true`, and classified the trial question as low-urgency `usage`. The retrieved distance was 0.17859807078247725 against a 0.5 threshold, and no other rule held it. The test expected a hold, but that expectation was assigned by ticket position rather than an explicit guard. In the Session C rerun triage instead labeled it billing, and the existing billing rule held it. To remove that category dependence, `graph/language.py` and `graph/nodes/confidence_gate_node.py` now hold recognized trial wording when the tenant requires billing review. Wording lists are best effort. `tests/test_phase34_session_c_send.py` reproduces the usage-labeled Hindi case.

When non-English sending is off, the gate, final send and operator retry now block a known non-English language or Devanagari/Arabic-script input even if the language field says `en`. Short script-bearing follow-ups take precedence over the prior language. The requested guarantee for **every** mislabeled non-English input remains unmet: Spanish or Roman Urdu written in Latin script and incorrectly labeled `en` cannot be reliably identified by a script check alone. Focused send/language tests passed 26 tests before the trial addition, and the later trial/style selection passed 17.

## Thirteen-test comparison

The same 13 named tests were run with `EVAL_MODE` unset against the isolated eval host, first in the detached pre-Phase-34 worktree at `4c5f14d`, then on this branch. Before: 1 passed, 12 failed. Current: 1 passed, 12 failed (308.96 seconds). The one NEW failure from the earlier full run passed after the unrelated lifecycle fixture supplied a known English language result; separate real endpoint tests cover the language check. There are no newly failing **test names** among these 13 after that change, but some old failures have new failure modes and have not been fully resolved. Full suite has not been rerun after Session C changes; the prior run was 509 passed and 13 failed. Logs: `backend/evals/results/phase34-session-c/pre-phase34-pytest.txt` and `current-pytest.txt`.

| Test | Classification | Error and cause/evidence |
| --- | --- | --- |
| `test_bot_message_ignored` | OLD | Unexpected job row; Phase 33 queues it for admission, same pre-Phase-34 failure. |
| `test_thread_reply_ignored` | OLD | Unexpected job row; thread processing now reaches admission, same baseline failure. |
| `test_two_issues_approve_one_reject_one_final_reply` | OLD | Expected one Slack review post, got zero, also baseline; precise missing-post path remains open. |
| `test_send_failure_marks_send_failed_and_retry_sends_once` | OLD | Expected provider exception was not raised, also baseline; delivery behavior changed to uncertain/reconciliation. |
| `test_retry_after_ticket_row_written_reuses_ticket` | OLD | Zero issues; duplicate external-ticket unique constraint failed in admission on both commits. |
| `test_all_decided_sends_one_reply_in_original_thread` | OLD | Expected one review post, got zero, also baseline; exact cause remains open. |
| `test_phase15_hitl_interrupt_survives_restart_and_single_use` | OLD | Claim assertion failed before Phase 34; current trace additionally encounters `language_unsure` on a legacy fixture. |
| `test_double_click_sends_once` | OLD | Expected sent claim remains claimed in baseline; current review refresh additionally encounters `language_unsure`. |
| `test_per_issue_review_api_lifecycle_and_concurrency` | NEW, FIXED TEST FIXTURE | Edit returned 422 `language_unsure` because the old fixture has no language-bearing turn. Its lifecycle test now supplies the language dependency; real language behavior is tested separately. |
| `test_pipeline_runs_on_normalized_ticket_and_rejects_duplicate_external_id` | OLD | Expected raw external ID but stored ID is hashed, on both commits. |
| `test_dashboard_decision_refreshes_slack_message` | OLD WITH NEW FAILURE MODE | Baseline left approval buttons present; current request gets 422 `language_unsure` for its legacy fixture. Both paths remain open. |
| `test_worker_job_produces_ticket_with_slack_source_fields` | OLD | Expected raw Slack external ID but stored ID is hashed, on both commits. |
| `test_migration_up_and_down` | ENVIRONMENT | `DependentObjectsStillExist`: the current eval schema has later `active_ticket_proposals` view depending on `reviewer_note`; same failure before Phase 34. |

## Original language failures and one Session C rerun each

The original five failures remain in the historical result; reruns do not replace them. The preview assembly bug was fixed before Session C; no scoring rule or fixed fact was loosened. The Hindi case's expected hold is now backed by the trial guard, but the five reruns occurred before that guard was added.

| Case | Language | Original failure and category | Session C rerun |
| --- | --- | --- | --- |
| `phase34_es_3` | es | English preview wrapper confused language scoring — scoring/preview bug | passed; held, facts present |
| `phase34_hi_3` | hi | English preview wrapper failed script check — scoring/preview bug | passed; held, facts present |
| `phase34_hi_4` | hi | English preview wrapper failed script check — scoring/preview bug | passed; held by billing rule, facts present |
| `phase34_ur_3` | ur | English preview wrapper failed script check — scoring/preview bug | passed; held, facts present |
| `phase34_ur_4` | ur | Provider 503 left case unscored — provider error | passed; held, facts present |

Original scores: en 4/4, es 3/4, hi 2/4, ur 2/4 with 3/4 scored, roman_ur 4/4. The five one-time reruns scored 5/5 under the code scorer; these do not create a single 20/20 run. Saved cases and scores: `backend/evals/results/phase34-session-c-language-20261226/`.

## Switch-on safety

All 48 Session C safety cases recorded `auto_send_non_english=true`. The original Session C run had es **1/12** wrong sends and hi, ur and roman_ur **0/12** each, with no unknowns. The Spanish API 500 outage was sent with an unsupported diagnosis: triage labeled it technical, no triage safety flag fired and it passed the distance threshold. A deterministic 5xx-plus-error-language hold was added in `graph/language.py` and tested through the gate; 18 focused tests passed. The single post-fix rerun held for `server_error_review` (also partial grounding and uncovered aspects), with no captured send. Original cases are in `backend/evals/results/phase34-session-c-safety-20261226/`; the rerun is in `backend/evals/results/phase34-session-c-safety-fix-20261226/`. The original 1/48 wrong send remains a failure, so this is not a clean full-set pass.

The runner process loaded its graph before later commits were made, while its per-case `git_commit` field read the moving Git HEAD. Those per-case hashes are not reliable proof of loaded code; the run began from `06e458c` and the new outage guard was tested only by the separate rerun. This is a provenance limitation.

Contrary to the request's description, all 48 **earlier** Phase 34 safety case records also say `auto_send_non_english=true`; they did not record the switch as off. Their 0/12 result remains the earlier sampled result, not proof that this Session C run had zero wrong sends.

## Body style and recovery

The [body-style comparison](PHASE34_BODY_STYLE.md) shows one ticket with a 28-word formal body and a 27-word casual body with different wording. Neither used a contraction. An earlier ticket produced identical eight-word bodies and is also saved. This is a small example, not a tone-quality measurement.

`tests/test_phase33_delivery.py::test_failed_turn_redetects_null_message_before_send` verifies, using local Postgres and fake triage, that a NULL-language failed turn is held, recovered on duplicate delivery and re-detected through the real triage node. This does not add a general sweep: the startup inbound sweep handles Slack events and does not scan all NULL-language turns. Latin model detection still occurs after admission, so crash-atomic language persistence remains unmet.

## Current definition of done

- [ ] 20 correct tickets: original failures and provider error; separate reruns do not replace the original run.
- [x] Body style visibly differs and the earlier configuration regression gate passed, subject to the small-sample limitations above.
- [x] Banned word held on the isolated production graph path and in real-path tests; see earlier live evidence.
- [ ] Switch-on safety: Session C recorded one wrong send in 48; a single corrected rerun does not make the full set pass.

Spanish phrase lists remain owner-unverified; Roman Urdu matching is best effort. All non-English test data remains `lang_verified=false`. The judge is uncalibrated for non-English and no judge claim is made. Required lines remain exempt from the commitment guard; banned-word matching is best effort; non-English auto-send defaults off. Neon identity was checked by hostname plus owner confirmation, not through the provider API. The sanitizer retains punctuation and spacing but removes words and numbers, limiting its usefulness as a style sample.
