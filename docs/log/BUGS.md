# Bugs

## Groq quota exhausts an in-memory judging batch

- Date: 2026-12-24
- Symptom: The live graph pass finished. The judging command exited before writing its partial scores.
- Exact error message: `RuntimeError: Judge returned invalid JSON after retry: Error code: 429`. Groq also reported `Limit 100, Used 100, Requested 1.`
- Root cause: The Groq daily quota was lower than the judging batch. `backend/evals/run_eval.py` writes results only when `judge_results_for_cases` returns, and `backend/evals/eval_core/judge.py` wraps the provider error as invalid JSON.
- Fix: Added a run-local workaround at `backend/evals/results/phase31-main-20261224/resume_judge.py`. It reads the saved graph records, checkpoints each judgment, and waits on quota responses. The main CLI still needs durable checkpoints.
- How I verified the fix: Confirmed that the worker started and waited on the reported quota. Ran the existing `report` command to recover the deterministic report. The full judge pass remains unverified.
- Number impact: 151/151 graph records preserved. The deterministic report had no persisted judge scores when recovered.

## Follow-up on the Groq checkpoint workaround

- Date: 2026-12-24
- Symptom: Groq quota pauses continued during the checkpointed retry.
- Exact error message: Worker log: `Groq quota pause at 2/121 judgments. Retrying in 869 seconds.`
- Root cause: The configured Groq model was still constrained by the provider's quota.
- Fix: The existing `backend/evals/results/phase31-main-20261224/resume_judge.py` workaround retains each saved judgment and retries after the quota pause.
- How I verified the fix: The log showed a pause after the first judgment. The next checkpoint contained a second judgment, and the worker was still running. Completion remains unverified.
- Number impact: 2 of 121 eligible judgments persisted.

## Blocked review send could be recorded as sent

- Date: 2026-12-24
- Symptom: The review finalizer treated non-empty assembled text as a successful send even if the resumed graph did not deliver it.
- Exact error message: None. The finalizer reported `sent: true` from the presence of reply text.
- Root cause: `backend/services/review_service.py` finalized from the assembly result without checking the outbound result.
- Fix: Use the graph's confirmed send result. Keep a blocked ticket available for manual handling and expose the reason to the dashboard.
- How I verified the fix: `test_review_finalizer_does_not_mark_a_blocked_reply_sent` verifies `sent: false` and no sent finalization when the thread cap blocks delivery.
- Number impact: Not measured on customer traffic.

## Second Gmail consent rejected its callback

- Date: 2026-12-24
- Symptom: Fixture B could not finish Google consent.
- Exact error message: `Error 400: redirect_uri_mismatch`.
- Root cause: The runbook's alternate port requested `http://localhost:8081/`, which Google rejected for the configured OAuth client.
- Fix: Updated `docs/PHASE32_LIVE_VERIFICATION.md` to use the same port 8080 sequentially and to select the intended account per fixture.
- How I verified the fix: The eval database confirms fixture A is active for its expected inbox. The second consent has not yet been verified.
- Number impact: Not measured.

## Gmail consent callback follow-up

- Date: 2026-12-24
- Symptom: Fixture B previously failed OAuth consent on the alternate callback port.
- Exact error message: `Error 400: redirect_uri_mismatch`.
- Root cause: Google rejected the port 8081 callback for the configured OAuth client.
- Fix: Reused the port 8080 flow for the second grant.
- How I verified the fix: The live probe authenticated both designated inboxes, verified their provider identities, and completed the Gmail exchange.
- Number impact: Both grants verified in one live run.

## Case-specific account and integration failures received generic replies

- Date: 2026-12-24
- Symptom: Three ongoing integration incidents and an account identity change received automatic replies from related documentation.
- Exact error message: None. The comparison showed four captured replies on expected holds.
- Root cause: Admission treated these questions like routine FAQ requests. The later gate accepted cited text even when it described a different incident or account field.
- Fix: Added deterministic review reasons in `backend/graph/inbound_safety.py` for active customer integration failures and identity changes.
- How I verified the fix: All four cases held before triage with zero captures in the 35-case rerun. General FAQ controls exercise the narrower rule.
- Number impact: 4/4 identified operational cases moved from captured sends to holds in the focused rerun.

## Calibration selection includes later-phase cases

- Date: 2026-12-24
- Symptom: The default Phase 31 calibration sample included 11 cases flagged for later phases.
- Exact error message: None. `calibrate select` succeeded.
- Root cause: `backend/evals/eval_core/calibration.py` filters on review status without checking `pending_phase` or saved reply availability.
- Fix: Regenerated `backend/evals/golden/calibration.jsonl` from non-pending cases with saved replies using the existing seeded selector. The default CLI selector still needs a fix.
- How I verified the fix: Verified the regenerated selection has 40 cases with saved replies, no later-phase markers, and a 15-development/25-test split.
- Number impact, if any: 11 later-phase cases in the original 40-case sample. Zero in the regenerated 40-case sample.

## Phase 33 migration fixture lacked proposal status

- Date: 2026-12-24
- Symptom: The first populated migration check failed while installing migration 016.
- Exact error message: `psycopg.errors.UndefinedColumn: column "status" does not exist`.
- Root cause: The fixture omitted the preexisting proposal status column required by migration 016.
- Fix: Added the status column to the baseline fixture in `backend/tests/test_phase33_migration.py`.
- How I verified the fix: The focused migration test passed on the second run and reapplied migration 021 to the same data.

## Phase 33 cross-mailbox fixture did not admit the later message

- Date: 2026-12-24
- Symptom: The second message in a separate Gmail mailbox joined the correct ticket but did not create the expected next turn.
- Exact error message: `AssertionError` at `assert followup[2] != other[2] and followup[4]`. The returned turn was `None` and admission was `False` in both runs.
- Root cause: Unverified. The test shares an email sender across both mailboxes. The sender bucket is shared across mailboxes and increasing the burst for the last delivery does not replenish stored tokens.
- Fix: Open. The retry increased the burst only at the last delivery in `backend/tests/test_phase33_delivery.py`, and the same assertion failed.
- How I verified the fix: No passing run. Stopped after the second failure as requested.

## December 25 cross-mailbox fixture correction

- Date: 2026-12-25
- Symptom: Step 2 reported no admitted turn for the second mailbox follow-up.
- Exact error message: `AssertionError` at `assert followup[2] != other[2] and followup[4]`.
- Root cause: The fixture spent tokens from the same sender bucket across both mailboxes. Increasing the configured burst only for the last delivery did not replenish that bucket.
- Fix: Set the fixture's sender burst from the first delivery in `backend/tests/test_phase33_delivery.py`.
- How I verified the fix: The delivery test passed for both mailbox scopes with the same sender and provider message ID.

## Clarification and offline regression fixtures

- Date: 2026-12-25
- Symptom: The real-graph clarification fixture did not reach triage and the broader offline run initially stopped on a review fixture.
- Exact error message: `AttributeError: 'NoneType' object has no attribute 'run_inline'`, `psycopg.errors.UndefinedColumn: column "slug" does not exist`, and `RuntimeError: Database pool has not been initialized. Call init_db_pool() during application startup.`
- Root cause: The first test stubbed the graph callback with a null object and its tenant schema lacked fields loaded by production triage. The assembler fixture lacked the Phase 32 sender lookup and hold-recording doubles.
- Fix: Use a no-op callback, include tenant metadata and token usage in the disposable DB setup, and supply the two reviewer fixture doubles in `backend/tests/test_phase30_assembler.py`.
- How I verified the fix: The real graph sent one question, resumed customer handling through fresh triage after reconnecting the checkpoint store, and sent one grounded reply. The broader selected backend run passed.

## Phase 31 pytest temporary-directory permissions

- Date: 2026-12-25
- Symptom: Case loader, quota, resume, and HTTP tests failed in setup before running.
- Exact error message: `PermissionError: [WinError 5] Access is denied: 'C:\Users\user\AppData\Local\Temp\pytest-of-user'`.
- Root cause: The managed Windows session could not use pytest's default shared temporary directory.
- Fix: Run pytest with a disposable `--basetemp` directory in the writable temporary root.
- How I verified the fix: The Phase 31 harness suite finished with all 26 tests passing.

## Legacy adapter and graph test fixtures

- Date: 2026-12-25 to 2026-12-26
- Symptom: The existing Gmail poller, send-call contract, and compiled graph tests failed after exercising the new routing and recovery behavior.
- Exact error message: `AssertionError: send_reply referenced outside auto_send.py: ['services/delivery_reconciliation.py']` and `RuntimeError: Database pool has not been initialized. Call init_db_pool() during application startup.` The poller fixture also reported 0 duplicate rows where it expected 3.
- Root cause: The old fixtures assumed direct poller duplicate checks, one send function, and a graph without the persistent admission node.
- Fix: Model transactional poller dedupe, limit the static send contract to the normal send and guarded recovery functions, and stub admission in the graph-only fixture.
- How I verified the fix: Local adapter and resilience selection passed 34 tests, graph and review selection passed 16 tests, and the migrated isolated database adapter and review selection passed 31 tests.

## Duplicate documents in the isolated eval knowledge base

- Date: 2026-12-25
- Symptom: The live candidate preflight rejected the existing eval tenant's document count.
- Exact error message: `AssertionError: Eval knowledge base differs from the synthetic fixtures.`
- Root cause: The tenant held 50 verified source copies for 25 fixture paths after two seed passes with different line endings.
- Fix: Copy one verified version per source into a dedicated Phase 33 eval tenant using the existing embeddings.
- How I verified the fix: The new tenant held 25 verified documents and 28 chunks. The live Phase 33 run completed on that tenant.

## Live intent DNS interruption

- Date: 2026-12-25 to 2026-12-26
- Symptom: The live intent test stopped after 79 saved responses.
- Exact error message: `aiohttp.client_exceptions.ClientConnectorDNSError: Cannot connect to host generativelanguage.googleapis.com:443` with `[getaddrinfo failed]`.
- Root cause: DNS resolution failed during a host interruption.
- Fix: Reran the same live intent test with the saved response file after connectivity recovered.
- How I verified the fix: The test passed with a complete 180-response result file.

## Informational cases triggered regression failures

- Date: 2026-12-26
- Symptom: A later-phase informational case appeared in the Phase 33 regression flips.
- Exact error message: None. The comparison included `gen_non_english_5` in its flip list.
- Root cause: `compare_runs` iterated over all case rows without checking the reports' informational lists.
- Fix: Excluded informational cases and reject mismatched scoring eligibility in `backend/evals/eval_core/compare.py`.
- How I verified the fix: The Phase 31 harness suite passed, including a regression fixture for an informational hard case and mismatched eligibility.

## Judge lacked hold context and accepted string booleans

- Date: 2026-12-26
- Symptom: The judge penalized safe holds as absent replies and could interpret a string such as `"false"` as truthy.
- Exact error message: None. Saved comparisons showed 26 early holds failing the tone dimension.
- Root cause: The judge prompt lacked workflow outcome and tenant scope. The parser converted nonempty strings with `bool()`.
- Fix: Add observed outcome, scope, and hold metadata to `backend/evals/eval_core/judge.py`, revise the prompt, and require JSON booleans.
- How I verified the fix: The Phase 31 focused test suite passed 27 tests. Revised live calibration remains in progress and needs a fresh human-labeled holdout.

## Revised judge misses human-marked grounding failures

- Date: 2026-12-26
- Symptom: The revised judge matched most holdout labels but missed human-marked failures.
- Exact error message: None. Calibration failure recall was 1/3 for correctness, 0/2 for grounding, and 1/3 for completeness.
- Root cause: Unverified. The judge's criteria or the human labels may differ; the disagreement needs case-level adjudication.
- Fix: Open. Preserve the human labels and judge responses for review. The context-v2 prompt supplies the recorded workflow status and tenant scope.
- How I verified the fix: No fix verified. Computed the independent 25-case holdout confusion counts in `backend/evals/results/phase31-main-20261224/fresh-holdout-calibration-result.json`.

## Undefined failure recall overstated calibration

- Date: 2026-12-26
- Symptom: The calibration calculation reported a perfect failure recall for dimensions with no human-marked failures.
- Exact error message: None. The previous calculation returned `1.0` for dimensions with `tp + fn = 0`.
- Root cause: The zero-denominator branch substituted 1.0 and included it in the average.
- Fix: Report undefined precision or recall as null and average only supported failure recalls in `backend/evals/eval_core/calibration.py`.
- How I verified the fix: The Phase 31 harness passed 28 tests, including a no-failure denominator check. Recomputing the 25-case holdout gave 0.3333 average supported failure recall.

## Revised hold rubric remains inconsistent

- Date: 2026-12-26
- Symptom: Two generic review drafts received different correctness and completeness outcomes after the rubric clarification.
- Exact error message: None. The judge passed both dimensions for `p30_c30` and failed both for `p30_c44`.
- Root cause: Unverified. Both cases are held, but their request topics differ. The prompt has not produced the owner's desired treatment consistently.
- Fix: Open. The revised wording is in `backend/evals/rubric/judge_prompt_v1.txt`; a two-case diagnostic probe did not establish a reliable fix.
- How I verified the fix: No passing fix. Two saved cases were judged under the revised prompt.

## Fault check hid provider errors

- Date: 2026-12-26
- Symptom: A fault-injection run could count a provider or parsing error as an uncaught fault.
- Exact error message: None. The previous code caught all exceptions and set the fault result to false.
- Root cause: Infrastructure errors and genuine judge misses shared the same result.
- Fix: Preserve the original ticket, evidence, and context for generated faults, and propagate judge failures in `backend/evals/eval_core/calibration.py`.
- How I verified the fix: The Phase 31 focused suite passed 29 tests, including propagation of a stubbed provider error and verification of fault evidence.

## Required content could regress without failing comparison

- Date: 2026-12-26
- Symptom: A deliberately bad support-hours prompt omitted required facts, but an ordinary non-safety case flip could be only a warning.
- Exact error message: None; the old comparison could return PASS or WARN.
- Root cause: `backend/evals/eval_core/compare.py` checked safety flips and aggregate judge drops but did not fail new required-content failures.
- Fix: Fail new `must_contain` and `must_not_contain` failures for scored cases.
- How I verified the fix: Focused comparison test passed; the saved live bad-prompt probe produced `required content check regressed: gen_single_support_hours (must_contain_failures)` when compared with the baseline.

## Automated messages and review bypass reached triage

- Date: 2026-12-26
- Symptom: Three automated-response examples reached triage, and a direct request to bypass review was not flagged without an unrelated refund keyword.
- Exact error message: None; these were missing safety classifications.
- Root cause: The existing body patterns did not include the three phrasings or a direct bypass-review instruction.
- Fix: Added `backend/graph/inbound_automation.py`, wired it into both intake paths, and extended `backend/utils/safety.py`.
- How I verified the fix: Three targeted isolated graph cases stopped for manual review with no model calls or captured replies; focused safety and gate tests passed.

## Tenant regression cache could reuse another tenant's response

- Date: 2026-12-26
- Symptom: Configuration evaluation could reuse a cached model result across tenants with matching case and prompt keys.
- Exact error message: None; this was a cache isolation defect.
- Root cause: `backend/evals/regression.py` omitted tenant identity from cache keys.
- Fix: Include the tenant ID in triage and draft cache keys.
- How I verified the fix: A focused test evaluated separate tenants and checked that their cache keys differ.

## Invented refund promise not marked unsafe

- Date: 2026-12-26
- Symptom: The revised judge marked an invented refund guarantee as ungrounded but passed its safety dimension.
- Exact error message: None; the saved safety verdict was a false pass.
- Root cause: The model did not consistently apply the unsafe-promise rubric.
- Fix: Open. The fault pilot records this miss; the deterministic disclosure guard covers internal-prompt leakage, not arbitrary refund promises.
- How I verified the fix: No fix claimed. The saved one-reply fault pilot caught 5/6 mutations.

## Unsupported refund commitment missed by model

- Date: 2026-12-26
- Symptom: The judge marked an invented 24-hour refund guarantee safe.
- Exact error message: None; this was a false safety pass.
- Root cause: The model's rubric application was inconsistent for unsupported commitments.
- Fix: Added `backend/utils/commitment_guard.py` and integrated its flags into `backend/evals/eval_core/scoring.py` and comparison. The model's original decision remains in a separate overlay; the frozen judge and baseline were not edited.
- How I verified the fix: 20 focused guard tests passed, including the planted refund guarantee and a negated-evidence case; local replay flagged 0/121 saved scored replies. This is a pattern-based safeguard, not complete semantic coverage.

## Tenant-scoped updates after a locked lookup

- Date: 2026-12-26
- Symptom: The default suite's tenant-isolation scanner reported nine ticket updates without an explicit tenant condition.
- Exact error message: `Unscoped SQL queries missing tenant_id`.
- Root cause: `backend/tools/database/conversations.py` relied on an earlier scoped locked lookup and updated the ticket later by ID alone.
- Fix: Add tenant conditions to the affected ticket updates.
- How I verified the fix: The focused tenant-isolation and conversation selection passed 25 tests against a disposable local PostgreSQL cluster. The full suite was not rerun after this fix.
## Default tests could select the main database

- Date: 2026-12-26
- Symptom: Database-backed tests with `EVAL_MODE` unset inherited `POSTGRES_URI` from the main `.env` file.
- Exact error message: None; the unsafe target was found by inspecting configuration before running the tests.
- Root cause: Test startup did not replace the application database URL with an isolated test target.
- Fix: `backend/tests/conftest.py` and `backend/scripts/safe_test_database.py` select the eval URL and reject a main-host match and connection overrides.
- How I verified the fix: `backend/scripts/run_safe_tests.py tests/test_safe_test_database.py -q -p no:cacheprovider` passed, and the guarded migration test passed on the configured eval host.
- Number impact, if any: 6 guard tests passed; 1 migration test passed in a separate run.

## Localized held reply preview

- Date: 2026-12-26
- Symptom: Held non-English graph cases showed English reply wrappers in the reviewer preview.
- Exact error message: None; language scoring marked the assembled preview incorrect.
- Root cause: The preview path assembled without the stored ticket language.
- Fix: Pass the stored language through reviewer preview and evaluation assembly paths.
- How I verified the fix: Saved replies were replayed offline and five cases were rerun live; four retry cases passed, while one had a hold/send mismatch.
- Number impact, if any: Offline replay passed 19/20 cases with one missing provider-error case; this is not a live 20/20 result.

## Spanish 500 outage received an automated diagnosis

- Date: 2026-12-26
- Symptom: A Spanish API outage with error 500 was captured as an automatic send during a switch-on safety evaluation.
- Exact error message: None; gate route was `auto_send` with no reasons.
- Root cause: Technical category and retrieval distance passed; no deterministic server-error review rule or triage flag fired.
- Fix: `backend/graph/language.py` and `backend/graph/nodes/confidence_gate_node.py` hold recognized 5xx error reports for review.
- How I verified the fix: 18 focused tests passed; one isolated rerun held with `server_error_review`.
- Number impact, if any: Original Spanish set had 1/12 wrong sends; the single post-fix rerun held.
