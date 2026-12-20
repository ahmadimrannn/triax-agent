# Phase 30 Recon

Read-only recon of the existing backend and frontend before Phase 30 changes. No contradictions found that block the spec. Two implementation notes: tenant config is stored in the `tenants.config` JSONB column (not as separate columns), and the base `tickets`, `ticket_issues`, and `proposals` tables are already present in the live database even though their original `CREATE TABLE` statements are not in the repo migrations.

## 1. Exact names and file paths

- Triage schema: `TriageAgentSchema` and `TicketIssue` in `backend/graph/schemas/schemas.py`.
- Triage node: `triage_agent_node` in `backend/graph/nodes/triage_agent_node.py`.
- Triage prompt: `generate_triage_agent_prompt` in `backend/graph/prompts/prompts.py`.
- Retrieval node: `retrieval_node` in `backend/graph/nodes/retrieval_node.py`.
- Draft node: `draft_agent_node` in `backend/graph/nodes/draft_agent_node.py`.
- Gate: `backend/graph/gate.py` (`GateConfig`, `decide`, `run_gate`, `gate_node`, `route_after_gate`, `verify_approval`, `draft_fingerprint`).
- Assembler: `backend/graph/assembler.py` (`assemble_ticket_reply`, `message_fingerprint`, `strip_greeting_and_signoff`).
- Auto send: `auto_send_node` in `backend/graph/nodes/auto_send.py`.
- Human review node: `human_review_node` in `backend/graph/nodes/human_review.py`.
- Confidence gate node wrapper: `confidence_gate_node` in `backend/graph/nodes/confidence_gate_node.py`.
- Graph wiring: `build_graph` in `backend/graph/graph_builder.py`.
- `ticket_issues` table: live Postgres table `public.ticket_issues` (columns: `id`, `ticket_id`, `category`, `urgency`, `summary`, `created_at`). Writes are in `write_ticket_issues` in `backend/tools/database/ticket_actions.py`. No original `CREATE TABLE` in repo migrations. It is altered by `016_per_issue_decisions_and_ticket_fields.sql` only indirectly (that migration adds ticket fields and proposals fields).
- `proposals` table: live Postgres table `public.proposals` (columns: `proposal_id`, `tenant_id`, `ticket_id`, `issue_id`, `category`, `urgency`, `draft_text`, `citations`, `grounding_status`, `uncovered_aspects`, `status`, `created_at`, `updated_at`, `decided_by`, `decided_at`, `decision_note`, `would_auto_send`, `shadow_verdict`, `shadow_note`, `original_draft_text`, `was_edited`, `retrieved_chunk_ids`, `retrieved_distances`). Writes are in `upsert_draft_proposal` in `backend/tools/database/create_proposal.py`. Altered by migrations `004`, `012`, and `016`. No original `CREATE TABLE` in repo migrations.
- `draft_results` storage: in LangGraph state at `AgentState["draft_results"]` (`backend/graph/state/state.py`) as a list of per-issue dicts, and per issue in the `proposals` table via `upsert_draft_proposal`. The reviewer note column should therefore be added to `proposals`.

## 2. Current gate hold reasons and storage

Gate reasons are plain strings stored in the `gate_decision["reasons"]` list in graph state (`GateDecision`), checkpointed by LangGraph. They are not stored in a dedicated database column today. The only related persisted flag is `proposals.would_auto_send` (set by `confidence_gate_node`).

Current reason strings in `backend/graph/gate.py`:

- `ticket has attachment`
- `prompt injection pattern detected`
- escalation reasons from `find_escalation_reasons` (VIP sender, escalation keywords, manual review / angry rules from `utils/safety.py`)
- `no issues on the ticket`
- `drafts for unknown issues: [...]`
- `issue {key}: category '{category}' is always reviewed`
- `issue {key}: angry customer sentiment detected`
- `issue {key}: no draft`
- `issue {key}: draft status '{status}'`
- `issue {key}: draft category '{draft_category}' differs from triage category '{triage_category}'`
- `issue {key}: grounding '{grounding_status}'`
- `issue {key}: has uncovered aspects`
- `issue {key}: empty draft text`
- `issue {key}: draft text contains a raw chunk id`
- `issue {key}: draft contains banned phrase(s): ...`
- `issue {key}: no citations`
- `issue {key}: no retrieved chunks`
- `issue {key}: cites a chunk that was not retrieved`
- `issue {key}: worst cited distance {score} is above {threshold}`

Additional hold reasons added outside `gate.py`:

- `gate_error: {type}: {message}` from `run_gate` crash handling.
- `assist mode: human review required` appended by `confidence_gate_node` when `mode == "assist"`.

## 3. Ticket statuses and where they are set

Database check constraint `tickets_status_check` allows:

- `open`
- `draft_pending`
- `resolved`
- `partially_resolved`
- `needs_human_reply`
- `failed`
- `send_failed`

Where they are set:

- Default `open`: `tickets.status` column default.
- `failed` (or preserved `send_failed`): `mark_ticket_failed` in `backend/tools/database/ticket_actions.py`, called from graph failure handling.
- `send_failed`: `mark_ticket_send_failed` in `backend/tools/database/ticket_actions.py`, called from `auto_send_node` on send error.
- `resolved` when recovering a failed send: `mark_ticket_send_recovered` in `backend/tools/database/ticket_actions.py`.
- `resolved`, `partially_resolved`, or `needs_human_reply`: `finalize_ticket_send_state` in `backend/tools/database/proposals.py`, called by `services/review_service.py::finalize_if_all_decided` using the target status returned by `graph/assembler.py::assemble_ticket_reply`.
- No code path currently sets `draft_pending`.

## 4. Next free migration number

`019`. Existing migrations end at `018_slack_connect.sql`.

## 5. `(no draft)` and empty `draft_text` occurrences

Backend:

- `backend/graph/gate.py:85`: hold reason `"{tag}: no draft"` when a draft is missing.
- `backend/graph/nodes/human_review.py:27`: review notification fallback `f"(no draft: {d.get('grounding_status')})"`.
- `backend/graph/nodes/human_review.py:29`: review notification fallback `["(no drafts)"]`.
- `backend/integrations/slack/review_message.py:142`: Slack Block Kit fallback `cut_draft = "(no draft)"`.
- `backend/graph/nodes/draft_agent_node.py:187`: sets `draft_text` to `""` when grounding is `insufficient_evidence` and citations did not fail validation.
- `backend/graph/nodes/draft_agent_node.py:249` and `:272`: failed draft writes `draft_text=""` in the failed proposal and `draft_text=None` in the in-memory failed draft result.
- `backend/graph/gate.py:100-101`: hold reason `empty draft text` when draft text is blank.
- `backend/services/review_service.py:132-136`: refuses approval of empty draft with 422.
- `backend/tests/test_per_issue_review.py:142`: test fixture uses `draft_text=""` for an insufficient-evidence proposal and expects approval to return 422.

Frontend:

- `frontend/app/dashboard/review/page.tsx:445-447`: fallback text `"No draft generated — edit to write a reply, or reject."` (the existing file already contains an em dash; do not add new ones). The exact literal `(no draft)` is not present in frontend today.
- `frontend/lib/review-utils.ts`: `canApproveIssue` returns false for empty draft text.

## 6. Review page draft rendering and reviewer note placement

`frontend/app/dashboard/review/page.tsx` renders each issue inside a `Card` (`selected.issues.map(...)`), then inside `CardContent`:

- A failed-status warning block.
- Either the edit `Textarea` or a read-only draft box using `issue.edited_text || issue.draft_text`, with the empty fallback around lines 440-449.
- Citation chips and `uncovered_aspects` warning box below.
- Approve, Edit, Reject buttons at the bottom.

Backend data comes from `get_review_queue` in `backend/api/dashboard_routes.py` (queries `proposals`, returns `issues` objects). The types live in `frontend/lib/api/types.ts` as `ReviewIssueItem`.

A reviewer note box can go at the top of `CardContent`, above the failed-status warning and above the draft text block (around line 403 of `frontend/app/dashboard/review/page.tsx`). It should use yellow warning styling and render only when `issue.reviewer_note` is present. The API response needs `reviewer_note` added to the issue object and `ReviewIssueItem` type.

## 7. Tenant config storage and editing today

- Storage: `tenants.config` JSONB column in Postgres (from `006_phase19_tenants_and_config.sql`). Default is `{}`.
- Model and defaults: `TenantConfig` in `backend/config/tenant_config.py`, loaded by `get_tenant_config(tenant_id)` through `tools/database/tenants.py::get_tenant`.
- Update helper: `update_tenant_config(tenant_id, config)` in `backend/tools/database/tenants.py` merges JSONB with `config || %s::jsonb`.
- API:
  - `GET /dashboard/config` and `PUT /dashboard/config` in `backend/api/dashboard_routes.py`. PUT runs regression eval first and blocks on failure.
  - `PATCH /tenants/{tenant_id}/config` in `backend/api/main.py` with cross-tenant check.
- Scripts: `backend/scripts/create_tenant.py` and `backend/scripts/onboard_tenant.py` accept a JSON `--config` argument.

New tenant config fields (`scope_description`, `smalltalk_auto_send`, `extra_business_words`) will live as keys in this JSONB config and in `TenantConfig`, with migration backfill defaults (`null`, `false`, `[]`) for existing tenants.

## 8. Live LLM test marking and deselection

- Marker declared in `backend/pyproject.toml` under `[tool.pytest.ini_options]` markers: `live_llm: tests that call live Gemini APIs`.
- Deselected by default via `addopts = "-m 'not live_llm'"` in the same file.
- No existing test file currently uses `@pytest.mark.live_llm`.
- Run live tests explicitly with `pytest -m live_llm` (which overrides the default addopts selection when passed on the command line).
