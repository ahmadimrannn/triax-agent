# Triax Agent

A multi-tenant AI customer support engine built with **FastAPI**, **LangGraph**, **Neon Postgres (`pgvector` + FTS)**, and **Next.js 16**. Triax ingests inbound support tickets from Gmail, Email Forwarding, Slack, and Webhooks, decomposes compound messages into independent issues, retrieves tenant-scoped documentation, drafts grounded replies, and enforces a **fail-closed deterministic safety gate** before any customer-facing message can be sent.

---

## Why Triax Agent

Most AI support demos wrap a single prompt around a vector search. That breaks in production when:
1. **A ticket contains multiple unrelated problems** (e.g., a failing webhook *and* a duplicate billing charge).
2. **An LLM sounds confident while citing wrong or ungrounded context.**
3. **Multi-tenant data leaks** occur because tenant filtering is left to ad-hoc application code.

Triax is designed around three production invariants:
- **Per-issue decomposition & review:** Tickets are split into independent issues, researched and drafted separately, and reviewed per issue before one unified reply is assembled and sent atomically.
- **Deterministic authorization:** LLMs never self-authorize customer replies. A pure-Python confidence gate + cryptographic SHA-256 hash check (`verify_approval`) sits between generation and sending, enforced by a static AST contract test.
- **Database-enforced multi-tenancy & idempotency:** Every tenant table is scoped by `tenant_id` (verified by cross-tenant integration tests and a static SQL audit), and inbound webhooks, job retries, and final customer sends are guarded by Postgres unique constraints.

---

## How a Ticket Moves Through the System

```
Inbound Ticket (Gmail / Email Forward / Slack / Webhook / API)
      │
      ▼
┌───────────────────┐   Splits into 1+ independent issues, detects language
│   triage_agent    │   & sentiment, persists `tickets` & `ticket_issues`
└─────────┬─────────┘
          │
          ▼
┌───────────────────┐   Hybrid search per issue: pgvector cosine distance
│  retrieval_node   │   + Postgres ts_rank_cd (`search_tsv` GIN), scoped by tenant_id
└─────────┬─────────┘
          │
          ▼
┌───────────────────┐   Structured draft per issue grounded in retrieved chunks;
│    draft_agent    │   preserves draft text for review if citations fail validation
└─────────┬─────────┘
          │
          ▼
┌───────────────────┐   Deterministic policy checks: attachments, prompt injection,
│  confidence_gate  │   VIP/escalation, angry tone, blocked categories, exact citations,
└─────────┬─────────┘   uncovered aspects, distance threshold, banned phrases, draft_hash
          │
     ┌────┴─────────────────────┐
     ▼                          ▼
  Pass (auto)              Hold / assist mode
     │                          │
     ▼                          ▼
┌───────────────────┐    ┌───────────────────┐
│     auto_send     │◄───│   human_review    │  LangGraph interrupt() in Postgres;
│ verify_approval() │    │ (Per-Issue Queue) │  Approve / Edit / Reject per issue;
│ adapter.send_reply│    └───────────────────┘  atomic `ticket_send_claims` lock
└───────────────────┘                           + plain-code reply assembler
```

---

## Key Features

- **Multi-Issue LangGraph Pipeline:** Decomposes compound tickets in `triage_agent_node`, runs isolated hybrid retrieval and drafting per issue, and preserves failed drafts (`status = 'failed'`) for human recovery.
- **Deterministic Fail-Closed Gate:** Enforces category blocklists (`billing`, `security`), attachment holds, prompt-injection/escalation/banned-phrase checks, exact retrieved-chunk citation validation, worst-case cosine distance thresholds, and `draft_hash` / `final_hash` integrity verification.
- **Per-Issue Human-in-the-Loop (HITL) Review:** Pauses via LangGraph `interrupt()` (`AsyncPostgresSaver`). Reviewers decide each issue independently (Approve, inline Edit, or Reject with required reason) in the Next.js Review Queue; once all issues are decided, `ticket_send_claims` guarantees exactly-once atomic assembly and delivery.
- **Omnichannel Adapters & Durable Queues:** Unified `ChannelAdapter` registry supporting Gmail OAuth polling, Inbound Email Forwarding (Resend), Slack Events + Block Kit interactions (resolved via Slack `team_id`), and generic HMAC Webhooks, backed by Postgres `inbound_events` and a `FOR UPDATE SKIP LOCKED` `jobs` + `dead_letter_jobs` worker (`backend/worker.py`).
- **Shadow, Assist & Auto Modes:** Run in `shadow` mode to measure `would_auto_send` accuracy without emailing customers, `assist` mode to require human sign-off on every reply, or `auto` mode for gated auto-sends.
- **Multi-Tenant Auth & Hardening:** Neon Auth + HMAC-signed Next.js BFF proxy (`/api/backend/[...path]`) with Postgres nonce replay protection (`proxy_nonces`), scrypt Bearer tokens, `X-Superadmin-Key` / `X-Service-Key` separation, Fernet-encrypted OAuth tokens at rest, and strict production `CORS_ORIGINS` enforcement.
- **Observability, Analytics & Evals:** End-to-end Langfuse tracing with PII redaction, per-tenant token/cost/accuracy reporting, 3-bucket (`correct`/`partial`/`wrong`) LLM-judge evals, and cached regression checks gating dashboard config updates.

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Backend API** | FastAPI, Python 3.12, `psycopg` 3 (`AsyncConnectionPool`) |
| **Agent Orchestration** | LangGraph + `AsyncPostgresSaver` checkpointing |
| **LLM & Embeddings** | Google Gemini (`LLM_MODEL_NAME`, `gemini-embedding-001` at 384 dims) |
| **Database & Search** | Neon Postgres + `pgvector` (HNSW cosine) + `ts_rank_cd` GIN full-text |
| **Background Jobs** | Postgres `FOR UPDATE SKIP LOCKED` queue (`backend/worker.py`) |
| **Storage & Email** | Cloudflare R2 (raw docs), Gmail API, Resend (`EmailForwardAdapter`) |
| **Frontend** | Next.js 16, React, TypeScript, Tailwind CSS, shadcn/ui, React Query |
| **Authentication** | Neon Auth (`@neondatabase/auth`) + HMAC-signed BFF proxy + scrypt JWT |
| **Observability** | Langfuse (`CallbackHandler` with PII redaction) |

---

## Project Structure

```text
triax-agent/
├── backend/
│   ├── api/
│   │   ├── main.py                # FastAPI app, CORS, webhooks, ticket & tenant endpoints
│   │   └── dashboard_routes.py    # Tenant-scoped /auth/* and /dashboard/* endpoints
│   ├── config/                    # Settings (env-configurable RPM/model), LLM limiter, TenantConfig
│   ├── evals/                     # 3-bucket LLM judge evals & cached config regression checks
│   ├── graph/
│   │   ├── graph_builder.py       # LangGraph state graph wiring
│   │   ├── graph_executor.py      # Execution, resume, and failure-to-job-queue recovery
│   │   ├── gate.py                # Deterministic confidence gate & draft_hash verification
│   │   ├── assembler.py           # Deterministic multi-issue reply assembler & final_hash
│   │   ├── nodes/                 # triage, retrieval, draft, confidence_gate, auto_send, human_review
│   │   ├── prompts/               # Triage and grounded drafting prompts
│   │   ├── schemas/               # Pydantic structured output schemas
│   │   └── state/                 # AgentState TypedDict
│   ├── integrations/              # ChannelAdapter registry: gmail, email_forward, slack, webhook
│   ├── migrations/                # Additive SQL migrations (001 through 017)
│   ├── tools/                     # db_pool, chunking, hybrid retrieval, proposals, jobs, analytics
│   ├── utils/                     # Auth, crypto (Fernet), resilience (429 retryDelay), safety, embeddings
│   ├── tests/                     # Pytest suite (unit, contract, auth audit, isolation, concurrency)
│   ├── worker.py                  # Background job & Gmail poller worker
│   └── run_tests.sh               # Default test suite runner (excludes live_llm)
└── frontend/
    ├── app/
    │   ├── (marketing)/           # Landing page & legal/pricing pages
    │   ├── (auth)/                # Sign-in, sign-up, OTP, password reset
    │   ├── api/backend/[...path]/ # Signed BFF proxy to FastAPI
    │   └── dashboard/             # Overview, Review Queue, Tickets, KB, Analytics, Evals, Settings
    ├── components/                # Sidebar, shadcn/ui primitives, charts, marketing components
    └── lib/                       # Typed API client, React Query hooks, review helpers & unit tests
```

---

## Getting Started

### Prerequisites
- Python 3.12+ (`uv` or `venv`)
- Node.js 20+
- Neon Postgres (or Postgres 15+ with `pgvector`)
- Google Gemini API key

### 1. Database Migrations
Apply all SQL migrations in `backend/migrations/` in numeric order (`001` through `017`) against your Postgres database:

```bash
for f in backend/migrations/*.sql; do
  psql "$POSTGRES_URI" -f "$f"
done
```

### 2. Backend Setup
Create `backend/.env` with your environment configuration:

```env
POSTGRES_URI=postgresql://...
GEMINI_API_KEY=...
LLM_MODEL_NAME=gemini-2.5-flash-lite
GEMINI_RPM=15
GEMINI_EMBEDDING_RPM=60
GEMINI_EMBEDDING_CONCURRENCY=5

DASHBOARD_AUTH_SECRET=<high-entropy-secret>
SUPERADMIN_API_KEY=<high-entropy-secret>
SERVICE_API_KEY=<high-entropy-secret>
APPROVAL_HMAC_SECRET=<high-entropy-secret>
CREDENTIALS_ENCRYPTION_KEY=<fernet-key>

CORS_ORIGINS=http://localhost:3000
ENVIRONMENT=development
```

Install dependencies and start the API + worker:

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

uvicorn api.main:app --reload --port 8000
# In a separate terminal:
python worker.py
```

### 3. Frontend Setup
Configure `frontend/.env.local` (Neon Auth URL/keys, `BACKEND_API_URL=http://localhost:8000`, and the same `DASHBOARD_AUTH_SECRET`), then run:

```bash
cd frontend
npm install
npm run dev
```

---

## Testing & Verification

- **Backend default suite** (skips `@pytest.mark.live_llm` by default in `pyproject.toml`):
  ```bash
  cd backend
  pytest -v --tb=short
  ```
  *Latest verified run:* `131 passed, 0 failed` (covering gate invariants, AST send-path contract, route auth audit, 3-tenant isolation + SQL audit, per-issue review & send-race locks, `429` retry/dead-letter recovery, proxy nonce replay, and DB pool concurrency).

- **Frontend checks:**
  ```bash
  cd frontend
  npm run typecheck
  npm run lint
  npm test
  ```
  *Latest verified run:* `0` TypeScript errors, `0` ESLint errors, `4 passed` unit tests.

---

## Known Limitations

- **Single-turn ticket workflow:** Designed for asynchronous email/Slack/webhook tickets rather than stateful multi-turn live web chat.
- **Checkpointer lock under high concurrency:** LangGraph's `AsyncPostgresSaver` uses a single `asyncio.Lock` per saver instance, which serializes checkpoint DB writes across concurrent requests.
- **Shared HNSW post-filtering:** Global `pgvector` HNSW indexes apply `WHERE tenant_id = %s` after ANN traversal; high-scale multi-tenancy should tune `hnsw.ef_search` or partition `document_chunks` by `tenant_id`.
- **Action tools are interfaces/mocks:** `CustomerContextProvider` and `ActionTool` interfaces exist in `backend/integrations/context_and_actions.py`, but live external refund/CRM connectors are not yet wired.

Currently working on these limitations!
