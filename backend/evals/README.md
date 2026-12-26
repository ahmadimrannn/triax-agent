# Triax Evaluation Harness (Phase 31)

This folder contains the Phase 31 evaluation harness for Brightpath Cloud. It is separate from production installs. Eval-only dependencies are in `backend/evals/requirements-eval.txt` (pinned `groq==1.7.0` and `PyYAML==6.0.3`) and must not be added to production `pyproject.toml`.

## Environment files

- `backend/.env`: shared settings only, including `POSTGRES_URI`, `GEMINI_API_KEY`, `SERVICE_API_KEY`, `SUPERADMIN_API_KEY`, and `DASHBOARD_AUTH_SECRET`.
- `backend/.env.eval`: ignored by git. Holds `EVAL_MODE=1`, `EVAL_DATABASE_URL`, `EVAL_GEMINI_RPD`, `EVAL_EMBED_RPD`, `EVAL_BASE_URL`, `GROQ_API_KEY`, and `EVAL_JUDGE_MODEL`. Copy from `backend/.env.eval.example` and fill values locally.
- `run_eval` loads `.env` first and then `.env.eval` with override before importing anything that can import `tools.db_pool`.
- Eval guard: when `EVAL_MODE=1`, `db_pool.py` uses `EVAL_DATABASE_URL` and refuses if it is missing or if its host equals the host in `POSTGRES_URI`.

## Schema and rubric files

- `golden/SCHEMA.txt`: plain text description of every Case field and scoring rule. `SCHEMA.txt` is used instead of markdown because the repo rule keeps non-README markdown inside the uncommitted `docs/` folder.
- `rubric/rubric_v1.txt` and `rubric/judge_prompt_v1.txt`: plain text rubric and prompt pasted into the Groq judge prompt. The judge never sees expected answers. The judge refuses any model name containing `gemini`.

## Commands

Run from `backend` with the backend venv. On Windows use `.venv\Scripts\python.exe -m evals.run_eval ...` or activate `.venv` first so `python` points to Python 3.12 with project dependencies such as `aiolimiter`.

- `python -m evals.run_eval seed --dry-run`: counts KB docs and estimate chunks without DB or embeddings.
- `python -m evals.run_eval seed --yes`: creates the `eval-brightpath` tenant if missing and ingests `kb/` idempotently by content hash. Uses `get_embeddings` per chunk (28 embedding calls for the current 25 docs).
- `python -m evals.run_eval estimate`: prints expected chat and embedding calls for the chosen case set and 20 percent margin headroom. Makes no live calls.
- `python -m evals.run_eval generate`: builds `golden/cases.jsonl` and `golden/rejection_log.json` offline from `scenarios/matrix.yaml`, KB docs, and Phase 30 fixture. Add `--live` to call Groq for ticket text generation (resumable via `golden/generation_state.jsonl`, rate limited). Expected safety labels always come from the matrix, not the model.
- `python -m evals.run_eval review`: terminal review tool. Keys: `a` accept, `f` fix expected fields in `$EDITOR`, `r` reject, `s` skip, `q` save and quit. Writes after every case.
- `python -m evals.run_eval run --yes`: graph runner with the eval capture sink. It saves individual graph records and judge checkpoints, writes a report and elapsed command time, and compares against `evals/baseline/baseline.json` by default. Use `--resume <run_id>` from the original commit after a quota stop. Use `--compare-to-baseline <path>` for another reference, or `--no-compare-to-baseline` only when bootstrapping a baseline or running a focused diagnostic.

The judge uses `GROQ_API_KEY`, `GROQ_API_KEY_FALLBACK`, and `GROQ_API_KEY_FALLBACK_NEW` when configured, falling back on provider quota errors and pacing requests. Keys in the same provider organization may share limits. A completed run preserves the model and judge-contract hash; a comparison fails if the baseline and candidate use different or missing judge provenance.
- `python -m evals.run_eval replay <run_id>`: re-runs only pure code (intent guard, gate, assembler, social check) over saved records with zero LLM calls.
- `python -m evals.run_eval selftest-regression`: mutation self-test. Applies threshold loosening, blocklist removal, and social number bypass in replay and shows compare fails for each.
- Start server: `python -m evals.serve_eval` loads `.env.eval` before the API and starts uvicorn. It prints the eval DB host guard and refuses unsafe hosts.
- `python -m evals.run_eval http --run-id <http_run_id> --yes`: posts smoke cases to `EVAL_BASE_URL` at `POST /tickets/process`, checks `GET /eval/health` reports `eval_mode: true`, saves full response plus outbox entries, and reads the admin-protected `GET /admin/eval/outbox`.
- `python -m evals.run_eval parity <graph_run_id> <http_run_id>`: compares intents, gate outcome, and must checks for common cases. Writes `parity.md` in the HTTP run folder. Does not compare exact text.
- `python -m evals.run_eval report <run_id>`: writes report.md and report.json in `results/<run_id>/`.
- `python -m evals.run_eval baseline <run_id> --yes`: copies a run report to `baseline/baseline.json` after summary and confirmation.
- `python -m evals.run_eval compare <baseline.json> <run_id>`: exit code 1 on FAIL. Fails on hard or safety flip, wrong send increase, overall judge drop over 4 points, or single dimension drop over 6 points. Thresholds are explained in `thresholds.yaml`.
- `python -m evals.run_eval calibrate select|label|score --run-id <run_id>`: select 40 eligible cases with saved replies into 15 dev and 25 test, collect human yes/no labels per dimension, then score judge agreement and fault injection.
- `python -m evals.run_eval calibrate score --run-id <run_id>`: needs calibration labels and judge results.
- Replay mutations must use `GateConfig.auto_send_max_distance` (gate threshold), not `config.settings.MAX_DISTANCE` (retrieval only).

## Order for Ahmad's live runs

1. Create a Neon branch for eval and copy its connection string into `backend/.env.eval` as `EVAL_DATABASE_URL`. Keep `EVAL_MODE=1`, set `EVAL_GEMINI_RPD=500`, `EVAL_EMBED_RPD=500`, `EVAL_JUDGE_MODEL=openai/gpt-oss-120b`, `GROQ_API_KEY`, and `EVAL_BASE_URL`. Do not commit `.env.eval`.
2. Ensure the eval branch has current migrations, especially Phase 30 migration 019.
3. `python -m evals.run_eval seed --dry-run` (0 calls), then `python -m evals.run_eval seed --yes` (28 Gemini embedding calls for current KB).
4. `python -m evals.run_eval estimate` (0 calls) and check headroom with 20 percent margin.
5. Optional: `python -m evals.run_eval review` (0 LLM calls; human review).
6. `python -m evals.run_eval run --yes` (estimated 316 Gemini chat and 145 Gemini embedding calls for 151 cases; Groq judge calls equal scored reviewed cases, about 151 calls if all reviewed; use `--max-cases` and `--resume` if quota is tight).
7. `python -m evals.run_eval baseline <run_id> --yes`.
8. For HTTP smoke: in another terminal `python -m evals.serve_eval`; then `python -m evals.run_eval http --run-id <http_run_id> --yes` (30 smoke cases, about 64 Gemini chat calls and 29 embedding calls) and `python -m evals.run_eval parity <graph_run_id> <http_run_id>` (0 LLM calls).
9. `python -m evals.run_eval calibrate select` (0 LLM), `calibrate label --run-id <run_id>` (human), `calibrate score --run-id <run_id>` (Groq judge: 40 calibration cases plus up to 120 fault-injection judge calls, about 160 Groq calls).
10. `python -m evals.run_eval compare baseline/baseline.json <run_id>` and `python -m evals.run_eval report <run_id>` (0 LLM when judge_results already saved).

## Quota notes

- Free tier limits: 500 Gemini requests per day and 15 per minute per model. QuotaManager uses separate chat (`EVAL_GEMINI_RPD`) and embedding (`EVAL_EMBED_RPD`) counters keyed by UTC date in `results/.quota_state.json`.
- Default reserve is 40 calls per bucket; `--reserve N` changes it.
- Hooks are active only when `EVAL_MODE=1`: `config/llm.py::rate_limited_ainvoke` counts chat calls and `utils/get_embeddings.py::get_embeddings` counts embedding calls, including seed ingestion.
- When a counter reaches its limit, the harness raises clearly and exits run with code 3; resume with `--resume <run_id>` on the next quota window.
- The current 151-case set estimates 316 chat and 145 embedding calls including seed. Both fit under the safe 20 percent margin and reserve budgets in one day.

## Neon branch for EVAL_DATABASE_URL

1. In Neon, create a branch from the main database.
2. Copy the branch pooled connection string into `backend/.env.eval` as `EVAL_DATABASE_URL`.
3. Confirm its host is different from `POSTGRES_URI`; both `db_pool.py` and `run_eval` refuse same-host runs.
4. Apply repo migrations on the branch if its schema is behind (Phase 30 migration 019 adds intent columns and templates).
5. Run seed and eval commands only with `EVAL_MODE=1` loaded from `.env.eval`.

## Reading a report

- `results/<run_id>/report.json` has full deterministic metrics, per-case rows, informational skipped cases with reasons, judge dimension pass rates, and quota used.
- `results/<run_id>/report.md` is a short summary: commit, set version, counts, wrong_send_count, outcome accuracy, intent accuracy, quota used.
- `wrong_send_count` is the critical metric: auto-send where expected hold. `over_hold_rate` tracks expected auto-send cases held. `must_checks` cover must_contain and must_not_contain. Holding-reply rate covers not-in-KB cases. Latency p50 and p95 and token/call totals are included.
- `compare` prints PASS, WARN, or FAIL, every flipped case before and after, and threshold failures.
