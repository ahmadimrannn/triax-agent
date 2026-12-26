# Phase 34 status

Incomplete; do not merge. Final backend run: 509 passed, 13 failed. Latin language detection is not atomic with message admission. See [Phase 34 report](PHASE34_REPORT.md).

- Step 1 in progress: 30 focused tests passed before the latest changes; Phase 33 database verification remains blocked because its session-scoped disposable-schema fixtures require local PostgreSQL and the configured eval endpoint is pooled. The attempted pooled-fixture run was stopped; it is not a pass. No step commit yet.
- Step 4: 2 focused tests passed; commit `60ea3d5`. Sanitization removes all words and numbers to avoid retaining names, preserving punctuation and spacing only; prompt integration remains in Step 5.
- Step 5: 6 focused tests passed; commit `9f97333`. Prompt and retrieval guidance is wired with fake-model tests; live cross-language retrieval remains unmeasured.
- Step 3: 46 focused template, config, and prompt tests passed; commit `abfeb66`. Non-English wording is owner-unverified.
- Step 6: 8 focused backend tests passed; frontend typecheck and targeted lint passed; commit `2745c70`. Eight saved-body style checks run without provider calls; live regression evidence remains open.
- Step 1: 46 focused tests passed, including local PostgreSQL claim, retry, ceiling, isolation, and revision cases; commit `485834d`. Commitment-guard integration remains open under the original Phase 34 safety requirements.
- Step 7: 48 focused data, quota, and Phase 31 tests passed; commit `8697176`. Runner has 76 cases, checkpoints graph results, makes no judge calls, and uses best-effort Latin word markers; seven of the original eight golden cases use unsupported languages and expect holds.
- Step 2 partial: 32 focused language, transaction, data, and quota tests passed; commit `55b8a36`. Script results and the message are committed together, and NULL is held as unsure. Latin classification still happens after admission, so a crash can leave a NULL language; holding a tenant database lock over the model call would weaken admission and concurrency, and the requested atomic Latin result remains unresolved.
- Step 8 first run: 482 passed, 19 failed, 4 warnings in 651.35 seconds with `EVAL_MODE` unset; generated `evals/results` was excluded from discovery because old directories deny access. The run overlaps later edits and is not a final verification; failure fixes and a fresh run remain open.
- Step 9: 3 focused setup and retrieval tests passed; commit `2159557`. Retrieval used 66 chat attempts and 125 embedding attempts, including retries and five miss-distance checks; Hindi and Roman Urdu each missed one native and one summary query, and Urdu missed one native query.
- Step 2 follow-up: 22 local language and transaction tests passed, including short-message reuse across linked tickets; changes are uncommitted while the live graph run is in progress. The Latin atomicity limitation remains.
- Step 10 initial graph: 75/76 cases completed, one Urdu case errored after provider 503; safety cases had 0/12 wrong sends in each of four languages. Original and offline replay evidence committed in `94f39b8`; targeted live retries are underway.
- Steps 10–12 live follow-up: five targeted retries completed; four passed and Hindi case 4 auto-sent where the case expected a hold. The banned-word run held with `banned_word` and no captured send; the style demo produced two distinct replies with no code violations. Evidence awaits checkpoint commit; regression gate and full suite are running.
- Step 10 follow-up: 4/5 targeted language retries passed; Hindi case 4 was captured as a send when its case expected a hold. Saved scores and cases: commit `2b7237c`.
- Step 11: style demonstration produced different greetings, required lines, word counts and sign-offs, with no code violations; commit `098f15d`.
- Step 12: live banned-word draft held with `banned_word`, zero captured sends; commit `7a5e3eb`.
- Step 13: live configuration regression gate passed; checkpointed evidence commit `45d9ddc`. Cumulative quota: 228 Gemini chat attempts, 202 embeddings, 0 Groq.
- Step 8 final attempt: 509 passed, 13 failed, 4 warnings in 565.61 seconds, with EVAL_MODE unset and generated eval results excluded from collection. Failures include legacy review fixtures without confident stored language, older Slack and retry assumptions, and migration 019 down versus the later view; suite remains unpassed.
- Steps 14–15: report and project logs written with measured results and remaining blockers; commit `2daebf3`.
