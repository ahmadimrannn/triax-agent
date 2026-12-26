# Triax Agent project map

## What Triax is

Triax is an AI support engine for teams that receive tickets through email, Slack, and webhooks. It splits a message into issues, retrieves the right team's knowledge, and drafts a reply for each issue. A rule-based gate and a review queue control which replies can be sent.

## Architecture and ticket flow

FastAPI receives tickets and serves the dashboard API. LangGraph runs the ticket workflow, Postgres stores tenant data and checkpoints, and a separate worker drains the inbound job queue. The Next.js dashboard uses Neon Auth and a server-side proxy to call the backend.

1. A channel adapter normalizes the incoming message. Durable intake records deduplicate deliveries, scope conversations to the tenant, and hold ambiguous automation or unsafe instructions before model calls.
2. Triage splits the ticket into independent issues. It assigns categories and intents so the rest of the workflow can handle each issue appropriately.
3. The graph searches the tenant's knowledge base for real issues. It drafts replies from the retrieved evidence and uses intent-specific paths for social messages, unclear requests, and out-of-scope issues.
4. The confidence gate checks each draft and selects auto-send or human review. Shadow mode records what the system would send, and assist mode requires review.
5. Reviewers approve, edit, or reject issues. The graph assembles one reply from the issue results, checks approval, and claims the send before calling the channel adapter.

## Folder structure

| Path | What it holds |
| --- | --- |
| [backend/api](../../backend/api) | FastAPI entry point, inbound routes, and dashboard API |
| [backend/graph](../../backend/graph) | LangGraph wiring, nodes, prompts, intent rules, gate, and reply assembler |
| [backend/tools](../../backend/tools) | Database pool, SQL data access, hybrid retrieval, and job helpers |
| [backend/integrations](../../backend/integrations) | Channel adapters and interfaces for customer context and actions |
| [backend/config](../../backend/config) and [backend/utils](../../backend/utils) | Tenant settings, model calls, retry handling, embeddings, and auth utilities |
| [backend/migrations](../../backend/migrations) | SQL schema and index changes |
| [backend/evals](../../backend/evals) and [backend/tests](../../backend/tests) | Evaluation corpus, runners, scoring, and application tests |
| [frontend/app](../../frontend/app) | Marketing, authentication, the backend proxy, and dashboard routes |
| [frontend/components](../../frontend/components) and [frontend/lib](../../frontend/lib) | UI components, API hooks, and frontend helpers |
| [docs](..) | Phase reports, current progress, and project memory |
| [docs/roadmap](../roadmap) | Project roadmap, release lanes, phase dependencies, and acceptance criteria |

## Key concepts and code

- **Triage and intent.** Triage finds the separate requests in one message and labels them. The intent guard can override a model label when the message warrants a safer path. See [triage_agent_node.py](../../backend/graph/nodes/triage_agent_node.py) and [intent_guard.py](../../backend/graph/intent_guard.py).
- **Retrieval augmented generation (RAG).** The system chunks knowledge documents and stores embeddings in Postgres. It combines vector similarity with full-text search to find evidence for each issue within its tenant. See [retrieval_node.py](../../backend/graph/nodes/retrieval_node.py) and [backend/tools](../../backend/tools).
- **Grounded drafts.** Drafting uses the retrieved evidence and records citations and uncovered details. The graph can still present a held draft to a reviewer when grounding fails. See [draft_agent_node.py](../../backend/graph/nodes/draft_agent_node.py).
- **Confidence gate and sending.** The gate checks policy, category, evidence, and approval before a reply can be sent. The assembler joins eligible issue replies, and the send node uses a database claim to prevent competing sends. See [gate.py](../../backend/graph/gate.py), [assembler.py](../../backend/graph/assembler.py), and [auto_send.py](../../backend/graph/nodes/auto_send.py).
- **Human review.** The graph checkpoints and pauses while staff decide what to do with each issue. The dashboard resumes the workflow when review is complete. See [human_review.py](../../backend/graph/nodes/human_review.py) and the [review screen](../../frontend/app/dashboard/review/page.tsx).
- **Multi-tenancy.** Tenant identity scopes tickets, knowledge, configuration, and reviews. The dashboard proxy forwards signed requests, and backend auth and database helpers use the tenant context. See [auth.py](../../backend/utils/auth.py) and [backend/tools/database](../../backend/tools/database).
- **Durable jobs.** The worker picks up queued work from Postgres and records failures that exceed the retry limit. This lets work resume after transient provider failures without relying on a request staying open. See [worker.py](../../backend/worker.py).
- **Evaluation.** Phase 31 replays synthetic tickets through the real graph on a separate database, captures outbound replies, and compares outputs to expected outcomes. It records deterministic scores and can also use a Groq judge for reply quality. See [the evaluation guide](../../backend/evals/README.md).

## Run locally

Use Python 3.12+, Node.js, a Postgres database with pgvector, and model credentials. Configure `backend/.env` from [the setup guide](../../README.md) and [the example](../../backend/.env.example), then apply the SQL files in `backend/migrations/` in numeric order. Set up `frontend/.env.local` with the Neon Auth settings, backend URL, and shared dashboard auth secret. Start the API, worker, and web app in separate terminals.

```sh
# API, from backend/
uv sync
uv run uvicorn api.main:app --reload --port 8000

# Worker, from backend/
uv run python worker.py

# Web app, from frontend/
npm ci
npm run dev
```

## Test locally

```sh
# From backend/
uv run python -m pytest -v --tb=short

# From frontend/
npm run typecheck
npm run lint
npm test
```

The default backend test configuration excludes the `live_llm` marker. For live evals, use the separate Neon branch and eval settings in [the Phase 31 runbook](../../backend/evals/README.md).

## Current status

- Implemented: Issue triage, hybrid retrieval, grounded drafting, gate, per-issue review, channel adapters, and dashboard.
- Verified on synthetic tickets: The live graph run saved 151 cases. In the revised reference, 105/121 intent labels and 92/121 send or hold outcomes matched; 7/121 were wrong-send outcomes. See [measured results](METRICS.md) and [case IDs](../PHASE31_REPORT.md#unexpected-auto-sends).
- Open: Phase 31 is closed under the owner-requested scope; its saved reference records seven wrong sends, unmeasured safety recall, and a six-case tenant config regression separate from the full golden suite. The Phase 33 judged comparison is quota-limited. See [Phase 31](../PHASE31_REPORT.md) and [Phase 33](../PHASE33_REPORT.md).
- Inbound safety: Channel signals feed a deterministic admission policy before model calls. PostgreSQL records repeat contacts and quota decisions. The final customer send checks disclosure and takes a daily conversation reservation. See the [Phase 32 report](../PHASE32_REPORT.md).
- Roadmap: Phases 30 to 32 have implementations, and the Phase 33 conversation branch has been built. Phase 31 is closed under the owner-requested scope with documented limitations; Phase 33 regression checks remain open. See [Phase 31](../PHASE31_REPORT.md) and [Phase 33](../PHASE33_REPORT.md).

## Phase 33 conversation branch

Migration 021 adds `conversation_messages`, `conversation_turns`, and `conversation_turn_claims`. It copies known inbound fields and confirmed outbound records, links unambiguous historical conversations, and preserves missing metadata. See [migration 021](../../backend/migrations/021_phase33_conversations.sql).

Gmail and Slack normalize provider identity and sender role before the conversation intake transaction. Intake deduplicates a provider delivery, locks the ticket, and records the message and admission decision. An admitted message joins the unclaimed turn or starts a new turn after a claim. Triage and drafting receive a recent admitted-message window. See [intake and turn storage](../../backend/tools/database/conversations.py) and [bounded context](../../backend/graph/conversation_context.py).

Clarifications require approval and confirmed delivery before a ticket waits on a customer. The answer starts fresh triage with the required field and saved question. Dashboard, Slack, and email actions are bound to the turn revision, while approval resumes the existing reviewer checkpoint. See [review service](../../backend/services/review_service.py).

Ticket detail and review show the chronological transcript. Uncertain replies support provider lookup, operator confirmation, and one operator-confirmed retry after a complete no-match result. The retry counts against the same daily send ceiling. See [transcript UI](../../frontend/components/dashboard/ticket-thread.tsx) and [delivery reconciliation](../../backend/services/delivery_reconciliation.py).

The branch's offline fixtures and full live graph run are saved. The Phase 33 comparison still flags two missing reviewer drafts, and the revised judged comparison is unfinished. See the [release checklist](PHASE33_PENDING.md).

Phase 31 judge inputs include workflow outcome, tenant scope, and hold reasons. Comparisons use a saved baseline and reject mismatched judge provenance; the baseline remains a historical reference with known wrong sends. See [the Phase 31 report](../PHASE31_REPORT.md).

Phase 33 has targeted fixes for ambiguous automation and bypass-review wording. The hybrid deterministic comparison still finds two missing reviewer drafts for early refund holds. The full revised-judge comparison is incomplete while Groq quota resets. See [the Phase 33 report](../PHASE33_REPORT.md).

A separate commitment guard flags unsupported refund, credit, and delivery promises without changing the frozen judge contract. The requested review-only refund draft is not implemented; see [the Phase 33 report](../PHASE33_REPORT.md).

Phase 34 remains incomplete on `feat/phase34-brand-voice`. The shared assembler checks final replies, and tenant style settings appear on the dashboard. Non-English sends default off; script overrides protect Devanagari and Arabic input even if the detected language is wrong, while Latin-script misclassification remains unresolved. A trial billing hold and server-error hold now reduce reliance on model categories. The Session C switch-on safety run captured one wrong send in 48; its fixed rerun held. Failed turns can re-detect NULL language on duplicate delivery, but no general NULL-language sweep exists. The 13-test comparison still has 12 failures that also failed before Phase 34, some with changed failure modes. See the [Phase 34 report](../PHASE34_REPORT.md).
