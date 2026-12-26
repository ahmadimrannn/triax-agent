# Metrics

## Live Phase 31 graph evaluation

- Date: 2026-12-24
- Metric: Synthetic ticket cases processed
- Value: 151 saved case records for 151 cases
- Before: No comparable completed run recorded.
- How measured: `(Get-ChildItem backend/evals/results/phase31-main-20261224/cases -File | Measure-Object).Count` and the report's `counts.total_cases`.
- Test setup: One full pass with one graph execution per case on a Windows workstation, Gemini `gemini-3.5-flash-lite`, isolated Neon eval database, and captured sends.
- Commit or file: `09b2d9b`, `backend/evals/results/phase31-main-20261224/report.json`.
- Safe to claim: Yes, as synthetic cases processed in this evaluation.
- Plain line for resume or LinkedIn: Ran Triax's ticket graph on 151 synthetic cases and saved a record for each case.

## Intent classification and routing

- Date: 2026-12-24
- Metric: Exact intent match and correct send or hold outcome
- Value: 105/121 correct intent results and 91/121 correct outcomes. The scorer flagged 8/121 unexpected auto-sends and 22/121 unexpected holds.
- Before: No comparable completed run recorded.
- How measured: `cd backend` and `python -m evals.run_eval report phase31-main-20261224`. Read `metrics.intent_correct`, `outcome_correct`, `wrong_send_count`, `over_hold_count`, and `total_scored_cases` from the output report.
- Test setup: 121 scored cases from 151 synthetic cases, one graph execution per case, Gemini `gemini-3.5-flash-lite`, Windows workstation, isolated Neon eval database. The eight unexpected replies were captured by the eval adapter.
- Commit or file: `09b2d9b`, `backend/evals/results/phase31-main-20261224/report.json`.
- Safe to claim: Yes for this synthetic dataset only. Use the counts and describe the setup.
- Plain line for resume or LinkedIn: On 121 scored synthetic cases, Triax matched the expected intents on 105 and made the expected send or hold decision on 91.

## Groq reply quality

- Date: 2026-12-24
- Metric: Replies passing every judge dimension
- Value: NOT MEASURED. Complete the checkpointed Groq pass on the 121 eligible cases and read the `judge.overall` counts.
- Before: No complete judge report.
- How measured: `(Get-Content backend/evals/results/phase31-main-20261224/report.json -Raw | ConvertFrom-Json).judge` returned no overall result.
- Test setup: One synthetic set with 121 eligible cases, Groq `openai/gpt-oss-120b`, Windows workstation.
- Commit or file: `09b2d9b`, `backend/evals/results/phase31-main-20261224/report.json`.
- Safe to claim: No.
- Plain line for resume or LinkedIn: Groq reply quality has yet to be measured for this run.

## Groq judging checkpoint

- Date: 2026-12-24
- Metric: Saved Groq judgments
- Value: 2 saved judgments out of 121 eligible cases at 14:07:50 UTC+05:00.
- Before: 0 saved judgments at worker startup for the same 121 eligible cases.
- How measured: `(Get-Content backend/evals/results/phase31-main-20261224/judge_checkpoint.json -Raw | ConvertFrom-Json -AsHashtable).Count`. The denominator is `counts.scored_cases` in `report.json`.
- Test setup: One synthetic eval set with 121 eligible cases, Groq `openai/gpt-oss-120b`, checkpointed worker on the Windows workstation.
- Commit or file: `backend/evals/results/phase31-main-20261224/judge_checkpoint.json` and `judge.stdout.log`.
- Safe to claim: No. This is progress on a small partial sample. It does not measure reply quality.
- Plain line for resume or LinkedIn: The worker saved 2 of 121 Groq judgments at the progress check.

## Phase 32 isolated safety checks

- Date: 2026-12-24
- Metric: Inbound safety routing and injection handling
- Value: 30/30 expected safety reasons and 0 automatic replies across 30 synthetic safety cases. 20/20 injection cases held before triage with 0 model calls and 0 replies.
- Before: No comparable measurement.
- How measured: `python -m pytest -q -rP tests/test_phase32_inbound_safety.py` with isolated eval environment and migration 020. See the report for the corrected sub-run.
- Test setup: Two synthetic sets of 30 and 20 cases, one graph execution per case, simulated inboxes, fake triage response for the sentiment fixture, Windows workstation and isolated Neon database.
- Commit or file: `backend/tests/test_phase32_inbound_safety.py` and [Phase 32 report](../PHASE32_REPORT.md).
- Safe to claim: Yes, for these synthetic fixtures only.
- Plain line for resume or LinkedIn: Verified zero automatic replies on 30 synthetic risk cases and stopped 20 synthetic injection messages before triage.

## Approved Phase 32 focused comparison

- Date: 2026-12-24
- Metric: Unexpected auto-send decisions, correct outcomes, and matching intents on the approved subset.
- Value: 5/29 unexpected auto-send decisions on expected holds, all captured. 27/35 correct outcomes and 25/35 exact intent matches.
- Before: Phase 31 reference had 8/29 unexpected auto-send decisions, 25/35 correct outcomes, and 30/35 exact intent matches.
- How measured: From `backend`, `python -c 'import runpy; runpy.run_path("evals/results/phase32-comparison-proposal/run_focus.py", run_name="__main__")'`. Read `comparison.json`.
- Test setup: One pass across 35 scored synthetic cases, 29 expected holds and 6 expected sends, Gemini on eval Neon, capture adapter and deterministic scoring on Windows.
- Commit or file: Reference `09b2d9b`, working tree `feat/phase-32-inbound-safety`, and [comparison JSON](../../backend/evals/results/phase32-approved-focus-20261224/comparison.json).
- Safe to claim: No, one focused pass with an overall failed regression verdict.
- Plain line for resume or LinkedIn: On 35 synthetic cases, Phase 32 improved the expected outcome count from 25 to 27 while intent matches fell from 30 to 25.

## Live Gmail loop probe

- Date: 2026-12-24
- Metric: Replies on a controlled Gmail loop probe.
- Value: 1 initiating probe, 1 automatic reply, and 0 follow-on replies.
- Before: Simulation only.
- How measured: From `backend`, run `python -c 'import runpy; runpy.run_path("../docs/phase32_live_gmail_probe.py", run_name="__main__")'` and read the resulting `gmail-loop.json`.
- Test setup: Single run with two live test Gmail inboxes, fixture triage, real reply template, and eval Neon on Windows.
- Commit or file: [Probe result](../../backend/evals/results/phase32-approved-focus-20261224/gmail-loop.json).
- Safe to claim: No, single run.
- Plain line for resume or LinkedIn: In one live Gmail probe, Triax sent one automatic reply and stopped the loop without a follow-on.

## Phase 32 follow-up on the approved subset

- Date: 2026-12-24
- Metric: Captured replies on expected holds and correct send-or-hold outcomes.
- Value: 1/29 captured replies on expected holds and 31/35 correct outcomes. Intent matched in 18/24 evaluated cases, with 11 policy skips among 35 cases.
- Before: 5/29 captured replies on expected holds and 27/35 correct outcomes.
- How measured: From `backend`, run `python -c 'import runpy; runpy.run_path("evals/results/phase32-comparison-proposal/run_focus_followup.py", run_name="__main__")'`.
- Test setup: Same 35 approved synthetic cases, one completed run with a DNS resume, Gemini and capture mode on eval Neon, Windows workstation.
- Commit or file: [comparison.json](../../backend/evals/results/phase32-fixed-focus-20261224/comparison.json).
- Safe to claim: No for general performance, one focused dataset with an open safety mismatch.
- Plain line for resume or LinkedIn: In a focused synthetic evaluation, I reduced captured replies on expected holds from 5 to 1 across 29 cases.

## Offline rescore after owner-approved outcome correction

- Date: 2026-12-24
- Metric: Unexpected captured sends and correct send/hold outcomes on corrected labels.
- Value: Phase 32 had 0/28 unexpected captured sends and 32/35 correct outcomes. It captured 4/7 expected sends.
- Before: Phase 31 had 7/28 unexpected captures, 26/35 correct outcomes, and 5/7 expected captures under the same corrected labels.
- How measured: From `backend`, `python evals/results/phase32-comparison-proposal/rescore_label.py` via `runpy.run_path` with the database disabled. Read `comparison.json`.
- Test setup: Same 35 saved synthetic Gemini cases, Windows workstation, deterministic offline scoring, zero new graph runs.
- Commit or file: [Rescored comparison](../../backend/evals/results/phase32-focus-label-revision/comparison.json).
- Safe to claim: Yes for the named focused subset only, with the corrected label disclosed. No production rate was measured.
- Plain line for resume or LinkedIn: On a 35-case synthetic comparison, the revised inbound safety workflow captured zero unexpected replies across 28 expected holds.

## Phase 31 calibration sample verification

- Date: 2026-12-24
- Metric: Prepared calibration cases and split sizes.
- Value: 40 cases, 15 development and 25 test. Each had a saved reply and no later-phase marker.
- How measured: From `backend`, loaded `evals/golden/cases.jsonl` with `load_cases`, filtered for `not case.pending_phase` and a populated `assembled_reply` in `evals/results/phase31-main-20261224/cases/<id>.json`, then called `select_calibration_cases` with its default seed and counted each split in the returned rows.
- Test setup: One deterministic sample from the saved Phase 31 synthetic run. No model calls or human labels.
- Commit or file: `backend/evals/golden/calibration.jsonl`.
- Safe to claim: Yes for sample composition. Judge agreement was not measured.
- Plain line for resume or LinkedIn: I prepared a 40-case judge calibration sample with 15 development cases and 25 test cases.

## Phase 33 populated migration

- Date: 2026-12-24
- Metric: Step 1 migration test outcomes.
- Value: 1 total, 1 passed, 0 failed, 0 skipped on the final run.
- How measured: From `backend`, set `PHASE33_TEST_POSTGRES_URI` to the disposable local PostgreSQL cluster and ran `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_phase33_migration.py`.
- Test setup: One run against a populated disposable PostgreSQL schema. Applied the migration twice. No model calls.
- Commit or file: `backend/tests/test_phase33_migration.py`.
- Safe to claim: No for rollout, one local migration fixture.
- Plain line for resume or LinkedIn: I verified the conversation migration twice against a populated PostgreSQL fixture in one passing test.

## Phase 33 delivery checks stopped on the second failed run

- Date: 2026-12-24
- Metric: Step 2 check results and duplicate delivery fixture.
- Value: 5 total, 4 passed, 1 failed, 0 skipped in each of 2 runs. The duplicate fixture submitted 4 copies of one inbound delivery and asserted 1 inbound row, 1 turn, and 1 provider attempt across 3 concurrent send calls.
- How measured: From `backend`, ran `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider tests/test_phase33_migration.py tests/test_phase33_delivery.py`.
- Test setup: Disposable local PostgreSQL schemas, one duplicate scenario per run, stubbed send adapter, no model calls.
- Commit or file: `backend/tests/test_phase33_delivery.py`.
- Safe to claim: No for release or production generalization. The focused check remains red.
- Plain line for resume or LinkedIn: In a local concurrency fixture, 4 identical deliveries produced 1 inbound row, 1 turn, and 1 stubbed provider attempt.

## Phase 33 local and isolated verification

- Date: 2026-12-25 to 2026-12-26
- Metric: Offline and isolated integration verification.
- Value: The selected backend run had 149 passes and 1 live deselection. The local adapter and resilience selection had 34 passes and 11 DB-specific deselections. The graph and review selection had 16 passes and 2 DB-specific deselections. The real isolated Postgres adapter and review run passed 31 tests, including those DB-specific paths. Frontend unit tests passed 11/11. Frontend typecheck and lint passed with 0 lint errors and 3 warnings.
- How measured: Ran pytest on the Phase 30 to 33 gate, eval, conversation, and migration files. Ran the adapter and review files separately on local fixtures and the migrated eval database with live model calls blocked. Ran `npm test`, `npm run typecheck`, and `npm run lint` from `frontend`.
- Test setup: Local disposable PostgreSQL and dedicated eval database. Model and channel doubles for application tests. Separate authorized live runs below.
- Commit or file: `bde3c76`, `a198578`, `5a7aa74`.
- Safe to claim: Yes for these selected verification runs.
- Plain line for resume or LinkedIn: I validated the conversation pipeline with 149 passing selected backend tests and 11 passing frontend tests.

## Phase 33 live graph and migration

- Date: 2026-12-25
- Metric: Full graph coverage, send outcomes, and populated migration.
- Value: 151/151 live cases saved in 2076.625 seconds in a single run. Phase 33 had 97/121 correct outcomes and 0 wrong sends. The Phase 31 graph reference had 92/121 correct outcomes and 7 wrong sends under the same corrected golden labels. Phase 33 preserved 295 populated eval tickets and backfilled 337 transcript messages.
- How measured: Ran `python evals/results/phase33-bde3c76/run_phase33.py` and `python evals/results/phase33-bde3c76/compare_phase31.py` from `backend`. Counted eval ticket and transcript rows before and after applying migration 021.
- Test setup: One full run on 151 synthetic fixtures with capture adapters. Isolated tenant seeded from 25 verified documents and 28 stored chunks. Model was Gemini.
- Commit or file: `bde3c76` and [graph comparison](../../backend/evals/results/phase33-bde3c76/phase31-comparison.json).
- Safe to claim: Yes for the named synthetic outcomes and migration fixture. The deterministic gate failed on 5 hard or safety cases.
- Plain line for resume or LinkedIn: I recorded zero wrong sends across 121 scored synthetic cases, compared with seven in the Phase 31 reference.

## Human calibration and judged comparison

- Date: 2026-12-26
- Metric: Judge coverage, human agreement, and full comparison.
- Value: 121/121 judgments per run. Phase 31 agreed with 174/200 human marks and matched all five marks in 26/40 cases. Phase 33 passed all dimensions on 67/121 cases and Phase 31 on 72/121. The judged comparison failed 12 criteria. All 26 judged Phase 33 cases held before triage failed tone.
- How measured: Resumed Groq from per-case checkpoints. Ran `python evals/results/phase31-main-20261224/score_human_calibration.py` and `python evals/results/phase33-bde3c76/compare_phase31.py` from `backend`.
- Test setup: 40 owner-labeled synthetic cases, 15 development and 25 holdout. The candidate used 36 prior scores with byte-identical judge inputs and 85 fresh judgments.
- Commit or file: [Phase 31 agreement](../../backend/evals/results/phase31-main-20261224/human-calibration-agreement.json) and [judged comparison](../../backend/evals/results/phase33-bde3c76/phase31-comparison.json).
- Safe to claim: Yes for the exact comparison sample. Phase 31 baseline promotion and Phase 33 release verification remain blocked.
- Plain line for resume or LinkedIn: I compared 121 fully judged cases per version and documented disagreement against 40 human-labeled cases.

## Phase 32 focused live safety and the live intent test

- Date: 2026-12-25 to 2026-12-26
- Metric: Focused safety outcomes and live intent verification.
- Value: Phase 33 captured 0/28 expected holds and 3/7 expected sends on the 35-case Phase 32 packet. The approved reference captured 0/28 expected holds and 4/7 expected sends. The live intent test passed with 180 responses, 3 executions each on 60 cases.
- How measured: Reused the exact 35 approved inputs in the Phase 33 live run and compared saved capture records. Ran `python evals/results/phase33-bde3c76/run_live_intent.py` after the graph run.
- Test setup: One isolated capture run on Gemini for the focused packet. Live intent test resumed from 79 saved responses after a DNS interruption.
- Commit or file: [Focused outcome comparison](../../backend/evals/results/phase33-bde3c76/phase32-outcome-comparison.json) and [intent results](../../backend/evals/results/phase33-bde3c76/live-intent-results.jsonl).
- Safe to claim: Yes for the observed fixture counts.
- Plain line for resume or LinkedIn: The focused live safety set captured no replies on 28 expected holds.

## Phase 31 comparator regression check

- Date: 2026-12-26
- Metric: Phase 31 harness tests.
- Value: 26 passed, 0 failed, 0 skipped.
- How measured: From `backend`, ran `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp <temporary-directory> tests/test_phase31_eval.py`.
- Test setup: One local test run with a stub model and temporary pytest directory.
- Commit or file: `backend/evals/eval_core/compare.py`.
- Safe to claim: Yes for this local test suite.
- Plain line for resume or LinkedIn: I verified the evaluation comparator with 26 passing harness tests.

## Phase 31 calibration assessment

- Date: 2026-12-26
- Metric: Agreement on the owner's existing calibration labels.
- Value: 174/200 dimension marks matched across 40 cases. The 25-case holdout had 109/125 matching marks. All five marks matched on 26/40 cases.
- How measured: Read `backend/evals/results/phase31-main-20261224/human-calibration-agreement.json`, generated by `python evals/results/phase31-main-20261224/score_human_calibration.py` from `backend`.
- Test setup: One saved Groq judge run and 40 owner-labeled synthetic tickets, with 15 development and 25 holdout cases.
- Commit or file: `docs/PHASE31_CALIBRATION_REVIEW.md`.
- Safe to claim: Yes for these descriptive counts. The holdout was subsequently inspected for diagnosis.
- Plain line for resume or LinkedIn: I compared judge and human decisions on 200 labels across 40 synthetic support tickets.

## Phase 31 judge context tests

- Date: 2026-12-26
- Metric: Phase 31 focused harness tests.
- Value: 27 passed, 0 failed, 0 skipped.
- How measured: From `backend`, ran `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp <temporary-directory> tests/test_phase31_eval.py`.
- Test setup: One local test run with stub model credentials. The test exercises held drafts and captured sends.
- Commit or file: `backend/evals/eval_core/judge.py` and `backend/tests/test_phase31_eval.py`.
- Safe to claim: Yes for this focused test run.
- Plain line for resume or LinkedIn: I verified 27 evaluation harness tests after adding workflow context to judge inputs.

## Revised judge development calibration

- Date: 2026-12-26
- Metric: Agreement between revised Groq judge and owner marks on development cases.
- Value: 63/75 matching dimension marks across 15 cases.
- How measured: Compared `judge-context-v2-dev.json` against the development split in `backend/evals/golden/calibration_labels.json` using `calibration_math`.
- Test setup: 15 saved synthetic development cases, one revised Groq judgment each. No new graph runs.
- Commit or file: `backend/evals/results/phase31-main-20261224/judge-context-v2-dev.json`.
- Safe to claim: No for independent validation. This is a development sample used to inspect the judge.
- Plain line for resume or LinkedIn: The revised judge matched 63 of 75 owner marks on 15 development cases.

## Revised judge independent holdout

- Date: 2026-12-26
- Metric: Human and judge agreement and failure detection on the fresh holdout.
- Value: 109/125 matching dimension marks across 25 cases. All five marks matched on 16/25 cases. Correctness failure recall was 1/3, grounding failure recall was 0/2, and completeness failure recall was 1/3. The existing harness reported average failure recall 0.5333, below its 0.70 threshold.
- How measured: Imported `fresh-independent-holdout.md` treating blanks as Y. Judged the 25 saved graph records with the context-v2 Groq prompt and computed `calibration_math`.
- Test setup: One independent set of 25 owner-labeled synthetic cases, five labels each, one revised judge judgment per case. Two dimensions had no human-marked failures.
- Commit or file: `backend/evals/results/phase31-main-20261224/fresh-holdout-calibration-result.json`.
- Safe to claim: Yes for the named sample and definitions. No general safety rate can be inferred from the small failure counts.
- Plain line for resume or LinkedIn: I compared 125 human and judge decisions across 25 independent synthetic support cases.

## Adjudicated holdout and supported failure recall

- Date: 2026-12-26
- Metric: Revised judge agreement and failure recall on the fresh human holdout.
- Value: 111/125 dimension marks agree across 25 cases after correcting two grounding marks. Failure recall was 1/3 for correctness and 1/3 for completeness. Grounding, tone, and safety had zero human-marked failures, so their failure recall was undefined. Average supported failure recall was 0.3333.
- How measured: Recomputed `calibration_math` from `fresh-holdout-human-labels-adjudicated.json` and `judge-context-v2-holdout.json`.
- Test setup: 25 owner-labeled synthetic cases, one revised Groq judgment per case. The owner clarified one mark and one was corrected against the saved retrieved chunk.
- Commit or file: `backend/evals/results/phase31-main-20261224/fresh-holdout-calibration-supported-recall.json`.
- Safe to claim: Yes for the named data and definitions. Each supported dimension has only 3 marked failures.
- Plain line for resume or LinkedIn: I compared 125 judge decisions with human labels and identified missing failure examples in three dimensions.

## Generic holding reply prompt probe

- Date: 2026-12-26
- Metric: Revised prompt on two known generic-hold disagreements.
- Value: The judge marked `p30_c44` incorrect and incomplete. It still marked `p30_c30` correct and complete.
- How measured: Judged two saved synthetic records using the revised prompt and configured Groq model. Saved both responses in `judge-context-v3-development-probe.json`.
- Test setup: Two cases previously used to diagnose the rubric. No new graph runs.
- Commit or file: `backend/evals/results/phase31-main-20261224/judge-context-v3-development-probe.json`.
- Safe to claim: No for independent validation. Two previously inspected cases.
- Plain line for resume or LinkedIn: NOT MEASURED for general performance. Independent holdout judgments are needed.

## Phase 31 focused checks after rubric revision

- Date: 2026-12-26
- Metric: Evaluation harness tests.
- Value: 29 passed, 0 failed, 0 skipped.
- How measured: From `backend`, ran `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp <temporary-directory> tests/test_phase31_eval.py`.
- Test setup: One local run using stub credentials and a disposable pytest directory.
- Commit or file: `backend/evals/eval_core/calibration.py` and `backend/tests/test_phase31_eval.py`.
- Safe to claim: Yes for this focused suite.
- Plain line for resume or LinkedIn: I verified 29 evaluation harness tests after correcting judge fault handling.

## Revised Phase 31 calibration and reference

- Date: 2026-12-26
- Metric: Agreement on the owner-labeled calibration set.
- Value: Original labels: 163/200 = 81.5% dimension marks; evidence-adjudicated labels: 165/200 = 82.5%. The adjudicated test split matched 107/125 = 85.6%.
- Before: Earlier judge matched 174/200 = 87% marks under a different rubric and input contract.
- How measured: Compared `judge-v5-owner-40.json` with `calibration_labels.json` and `owner-labels-v5-adjudicated.json` using `calibration_math`; results are in `owner-labels-v5-adjudicated-agreement.json`.
- Test setup: 40 saved synthetic tickets, five dimensions each, configured Groq judge. The rubric was refined using previously inspected cases; two grounding labels were adjudicated against the retrieved evidence.
- Commit or file: `backend/evals/results/phase31-main-20261224/owner-labels-v5-adjudicated-agreement.json`.
- Safe to claim: No for independent validation or general judge reliability. Grounding, tone, and safety failure recall are not measured because the adjudicated labels contain no failures in those dimensions.
- Plain line for resume or LinkedIn: On 40 saved synthetic tickets, the revised judge matched 165/200 adjudicated dimension marks.

## Saved reference and focused regression checks

- Date: 2026-12-26
- Metric: Saved baseline, fault pilot, and targeted verification.
- Value: The reference contains 151 cases, including 121 scored cases; 58/121 scored replies passed all judge dimensions, and 7/121 had wrong-send outcomes. The fault pilot caught 5/6 mutations of one reply. Three targeted automated-message graph runs produced 3/3 manual-review holds, 0 model calls, and 0 captured replies. The latest combined focused pytest selection passed 17 tests and deselected 27; a later fallback and comparison selection passed 4 tests and deselected 31.
- Before: The checked-in baseline was an empty placeholder.
- How measured: `python -m evals.run_eval baseline phase31-rejudged-v5-09b2d9b --yes`, `python -m evals.run_eval compare evals/baseline/baseline.json phase31-rejudged-v5-09b2d9b`, `judge-v5-fault-pilot-combined.json`, `target-verification.json`, and focused pytest runs of `tests/test_phase31_eval.py`, `tests/test_phase33_automation_regression.py`, and the billing and security gate test.
- Test setup: Saved synthetic graph records and one local run for each focused test selection; the fault sample is one development reply, and the three automation cases are informational in the golden set. Original full-run duration: NOT MEASURED; an instrumented full graph run would be needed.
- Commit or file: `backend/evals/baseline/baseline.json`; `backend/evals/results/phase33-automation-targeted-20261226/target-verification.json`.
- Safe to claim: No for general safety, fault detection, or performance; the targeted and fault samples are small. The numbers describe the specified saved run and tests.
- Plain line for resume or LinkedIn: I saved a 151-case synthetic evaluation reference and verified three automated-message holds with zero captured replies in that targeted run.

## Commitment guard and backend checks

- Date: 2026-12-26
- Metric: Saved-case commitment guard, focused tests, and default backend run.
- Value: 0/121 saved scored replies flagged. Commitment guard tests: 20 passed. Tenant and conversation focused selection: 25 passed. The default backend run produced 358 passed, 15 failed, and 8 collection errors.
- Before: The saved one-reply fault pilot missed an invented refund promise in its safety dimension.
- How measured: Local replay of `judge-final-v5.json` through `unsupported_commitments`; `pytest -q tests/test_commitment_guard.py`; focused `pytest` on `test_phase33_delivery.py`, `test_phase33_automation_regression.py`, and the tenant-scope test; default `pytest -n 4 --dist loadfile` with EVAL_MODE unset.
- Test setup: 121 saved synthetic scored cases, one run per focused selection, and one full run using the isolated eval database and a disposable local PostgreSQL cluster. The full run preceded the later tenant-scope fix and final guard test. No Gemini or Groq evaluation calls were made.
- Commit or file: `backend/utils/commitment_guard.py`; `backend/evals/results/phase31-main-20261224/judge-v5-commitment-overlay.json`.
- Safe to claim: No for general commitment detection or a passing full suite. The results describe this dataset and test setup only.
- Plain line for resume or LinkedIn: I checked 121 saved synthetic replies with a deterministic commitment guard and recorded the full backend test results.

## Phase 33 branch push verification

- Date: 2026-12-26
- Metric: Focused evaluation and intake-safety tests.
- Value: 64 passed, 0 failed.
- Before: The preceding default suite produced 358 passed, 15 failed, and 8 collection errors before subsequent focused fixes.
- How measured: From `backend`, ran `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp <temporary-directory> --tb=short tests/test_phase31_eval.py tests/test_commitment_guard.py tests/test_phase33_automation_regression.py`.
- Test setup: One local run with stub provider credentials, a stub database URL, and EVAL_MODE unset; no provider calls.
- Commit or file: `backend/tests/test_phase31_eval.py`, `backend/tests/test_commitment_guard.py`, `backend/tests/test_phase33_automation_regression.py`.
- Safe to claim: Yes for this focused selection; no for full-suite or release readiness.
- Plain line for resume or LinkedIn: I verified 64 focused evaluation and intake-safety tests.
## Phase 34 focused offline tests

- Date: 2026-12-26
- Metric: Focused test results
- Value: 64 passed
- Before: NOT MEASURED
- How measured: `cd backend; .\.venv\Scripts\python.exe -m pytest tests/test_phase34_language.py tests/test_phase34_patterns.py tests/test_phase34_config.py tests/test_phase34_style_checks.py tests/test_phase30_triage_prompt.py tests/test_phase33_automation_regression.py tests/test_graph_gate.py -q -p no:cacheprovider`
- Test setup: 64 tests, one run; no live model or embedding calls.
- Commit or file: `backend/tests/test_phase34_language.py` and the other test files in the command; uncommitted Phase 34 work.
- Safe to claim: no; this single focused run does not verify the full phase.
- Plain line for resume or LinkedIn: A focused offline test selection passed 64 tests in one run.

## Phase 34 migration verification

- Date: 2026-12-26
- Metric: Existing message rows preserved with safe language defaults
- Value: 821/821 rows
- Before: 821 rows; neither migration column existed.
- How measured: `.\.venv\Scripts\python.exe scripts/apply_phase34_migration.py`
- Test setup: One run against the isolated eval Neon database; migration executed twice in the same transaction.
- Commit or file: `backend/migrations/022_phase34_message_language.sql`
- Safe to claim: no; one database and one run.
- Plain line for resume or LinkedIn: Migration verification preserved 821/821 existing eval message rows with safe language defaults.

## Phase 34 isolated evaluation and suite

- Date: 2026-12-26
- Metric: Backend suite and translated safety cases
- Value: 509 passed, 13 failed; 0/12 wrong sends in each of four translated safety sets.
- Before: NOT MEASURED under this exact setup.
- How measured: `cd backend; python scripts/run_safe_tests.py -n 4 --dist loadfile --ignore=evals/results -q -p no:cacheprovider`; `python -m evals.phase34.score_saved` on saved graph cases.
- Test setup: One backend run; 48 synthetic safety tickets, captured sends, four languages; generated eval results excluded from test discovery.
- Commit or file: `docs/PHASE34_REPORT.md`; `backend/evals/results/phase34-graph-20261226/`.
- Safe to claim: no; the suite failed and the safety set is small and unverified.
- Plain line for resume or LinkedIn: NOT MEASURED for a production safety claim.

## Session C safety and test comparison

- Date: 2026-12-26
- Metric: Switch-on translated safety wrong sends; 13-test comparison
- Value: 1/12 Spanish wrong sends, 0/12 each Hindi, Urdu and Roman Urdu; 1 passed and 12 failed in the 13-test comparison.
- Before: The same 13 tests produced 1 passed and 12 failed on commit `4c5f14d`.
- How measured: `python -m evals.phase34.run_cases --session-c` and saved code scores; pytest output in `backend/evals/results/phase34-session-c/`.
- Test setup: One isolated graph run of 48 unverified synthetic safety cases; one current and one baseline test run. A separate rerun held the Spanish case after a guard fix.
- Commit or file: `docs/PHASE34_REPORT.md`.
- Safe to claim: no; synthetic sample is small, one wrong send occurred and tests failed.
- Plain line for resume or LinkedIn: NOT MEASURED for a production safety claim.
