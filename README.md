# Triax Agent

Triax is an AI-assisted customer support system for teams handling email, Slack, and webhook tickets. It separates messages into issues, retrieves tenant-specific knowledge and eligible customer context, and prepares replies for automated checks or human review.

**Project status:** Active development. The repository contains the core ticket workflow and connector implementations, but a clean database bootstrap and full production deployment have not been demonstrated here. Use a test environment and verify integrations before handling real customer data.

## What it does

- **Process support tickets:** Normalize inbound messages, classify issues, retrieve relevant knowledge, and draft responses.
- **Keep people in control:** Reviewers can approve, edit, or reject held issues. Shadow, assist, and auto modes support different levels of automation.
- **Apply deterministic checks:** A gate checks drafts and evidence before sending; uncertain or unsafe cases are held for review.
- **Use customer context:** Connector code supports configured REST and SQL sources and Shopify, Stripe, and HubSpot integrations. Access to provider data depends on identity, credentials, and provider configuration.
- **Handle work asynchronously:** Postgres-backed inbound events and jobs support retries and worker processing; a separate worker handles background work.
- **Operate across tenants:** Tenant-scoped data access, authentication, and channel configuration are built into the application.

## How it works

```text
Email / Slack / webhook / API
             |
             v
     Inbound admission and identity
             |
             v
    Triage and customer context
             |
             v
  Knowledge retrieval and drafting
             |
             v
     Deterministic safety gate
       /               \
  Eligible          Held for review
       \               /
        v             v
       Reply assembly and delivery
```

FastAPI accepts requests and channel events. LangGraph coordinates processing, and Postgres stores tickets, jobs, review state, and checkpoints. The Next.js dashboard communicates with the backend through a signed server-side proxy. Delivery depends on the configured channel and its external provider; a local send claim does not by itself guarantee exactly-once delivery by a remote service.

## Technology

| Area | Stack |
| --- | --- |
| API and workflow | Python, FastAPI, LangGraph |
| Data and retrieval | Postgres, pgvector, full-text search |
| Models | Google Gemini via LangChain |
| Dashboard | Next.js, React, TypeScript, Tailwind CSS |
| Authentication and storage | Neon Auth, signed backend proxy, Cloudflare R2 |
| Integrations | Gmail, email forwarding, Slack, webhooks, commerce and CRM connectors |

## Getting started

### Prerequisites

- Python 3.12 or newer and Node.js 22 (used by the frontend Docker image).
- Postgres with pgvector, a Gemini API key, and a Neon Auth instance for dashboard sign-in.
- A provisioned Triax database containing the base schema. **The checked-in migrations are incremental:** the first migration alters an existing `tickets` table, so they cannot initialize an empty database on their own. The base schema is not provided as a bootstrap in this repository.
- Credentials and configuration for any channel, storage, or provider integration you intend to use.

The steps below assume an existing compatible database. They do not establish a fresh-install path until the base schema is available.

### 1. Configure and run the backend

From the repository root, create a virtual environment and install dependencies:

```bash
cd backend
python -m venv .venv
# macOS/Linux
source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Copy `.env.example` to `.env`, then fill in the database URI, Gemini key, and appropriate secrets. For example:

```bash
# macOS/Linux
cp .env.example .env
# Windows PowerShell: Copy-Item .env.example .env
```

At minimum, configure `POSTGRES_URI`, `GEMINI_API_KEY`, `DASHBOARD_AUTH_SECRET`, `SUPERADMIN_API_KEY`, `SERVICE_API_KEY`, and `CREDENTIALS_ENCRYPTION_KEY` as appropriate to your deployment. Connector credentials also need `TRIAX_VAULT_MASTER_KEY`; channel and provider settings are feature-specific. See [`backend/.env.example`](backend/.env.example) for the available example settings. Keep secrets out of version control.

Apply the incremental migrations appropriate to your existing schema. The runner executes every top-level SQL file in sorted order and does not track applied versions, so review the files and back up the database before running it against an existing environment:

```bash
python -m tools.database.run_migrations
```

Start the API and, in a second terminal with the same environment activated, the worker:

```bash
uvicorn api.main:app --reload --port 8000
```

```bash
python worker.py
```

When the API starts successfully, its interactive API reference is available at [localhost:8000/docs](http://localhost:8000/docs).

### 2. Configure and run the dashboard

Create `frontend/.env.local` with the values for your environment:

```env
NEON_AUTH_BASE_URL=<your-neon-auth-url>
NEON_AUTH_COOKIE_SECRET=<your-cookie-secret>
BACKEND_API_URL=http://localhost:8000
DASHBOARD_AUTH_SECRET=<same-secret-as-backend>
```

Then, from a separate terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open [localhost:3000](http://localhost:3000). Sign in using the configured Neon Auth instance, then configure a tenant, knowledge sources, and the channels needed for your workflow. End-to-end operation requires the corresponding provider accounts and credentials.

## Testing

Run commands from the indicated directory. Some backend integration tests require a configured, isolated Postgres test database; inspect test fixtures and environment requirements before running them. Never point tests or development seed scripts at production data.

```bash
cd backend
python -m pytest -v --tb=short
```

The default pytest configuration excludes tests marked `live` and `live_llm`; these contact external providers and require separate configuration. The evaluation harness has its own [instructions](backend/evals/README.md).

```bash
cd frontend
npm run typecheck
npm run lint
npm test
```

## Repository layout

```text
backend/
  api/             FastAPI routes and integration endpoints
  graph/           Workflow, retrieval, drafting, gate, and review
  identity/        Customer identity resolution
  connectors/      External data providers, credentials, and recovery
  integrations/    Inbound and outbound channel adapters
  migrations/      Incremental database migrations
  tools/           Database and shared tooling
  evals/           Evaluation harness
  tests/           Backend tests
  worker.py        Background worker
frontend/
  app/             Next.js pages, dashboard, and backend proxy
  components/      Dashboard and UI components
  lib/             API clients, helpers, and frontend tests
render.yaml        Example Render service configuration
```

## Operational boundaries

- The migration runner is not a fresh-database bootstrap or a migration version tracker. Establish the base schema and a controlled migration process before deployment.
- Provider setup and permissions vary. Gmail identity proof is currently suppressed pending provenance validation, so Gmail order auto-send is unavailable.
- Some provider flows have only been exercised in sandbox or limited tests; public-app approval, live verification, and tenant-specific production configuration remain separate work.
- Remote writes can have uncertain outcomes after timeouts. Inspect the provider and reconcile the outcome before retrying a CRM note.
- The included Render configuration defines API and frontend services; a deployment also needs a separately managed worker, database, secrets, and integration configuration. Treat it as a starting point, not a complete production deployment.

## Contributing

Before changing behavior, inspect the relevant code and tests, run the checks appropriate to the change, and describe any configuration or migration impact in the proposed change. Keep credentials and customer data out of commits and test fixtures.
