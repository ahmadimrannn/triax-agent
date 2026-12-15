-- Phase 3 & 4: Per-issue decisions, atomic ticket send claim, ticket sender/subject/error, and retrieved chunks metadata

ALTER TABLE tickets
    ADD COLUMN IF NOT EXISTS sender TEXT,
    ADD COLUMN IF NOT EXISTS subject TEXT,
    ADD COLUMN IF NOT EXISTS last_error TEXT;

ALTER TABLE tickets DROP CONSTRAINT IF EXISTS tickets_status_check;
ALTER TABLE tickets ADD CONSTRAINT tickets_status_check
    CHECK (status IN ('open', 'draft_pending', 'resolved', 'partially_resolved', 'needs_human_reply', 'failed'));

ALTER TABLE proposals
    ADD COLUMN IF NOT EXISTS retrieved_chunk_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS retrieved_distances JSONB NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE proposals DROP CONSTRAINT IF EXISTS proposals_status_check;
ALTER TABLE proposals ADD CONSTRAINT proposals_status_check
    CHECK (status IN ('drafted', 'pending_approval', 'auto_sent', 'approved', 'rejected', 'failed'));

CREATE TABLE IF NOT EXISTS issue_decisions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id UUID NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    issue_id TEXT NOT NULL,
    tenant_id UUID NOT NULL REFERENCES tenants(id),
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
    edited_text TEXT,
    reject_reason TEXT,
    decided_by TEXT NOT NULL,
    decided_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_issue_decisions_ticket_issue UNIQUE (ticket_id, issue_id)
);

CREATE INDEX IF NOT EXISTS idx_issue_decisions_tenant_ticket
    ON issue_decisions (tenant_id, ticket_id);

CREATE TABLE IF NOT EXISTS ticket_send_claims (
    ticket_id UUID PRIMARY KEY REFERENCES tickets(id) ON DELETE CASCADE,
    tenant_id UUID NOT NULL REFERENCES tenants(id),
    status TEXT NOT NULL DEFAULT 'claimed' CHECK (status IN ('claimed', 'sent', 'no_send')),
    final_message TEXT,
    final_hash TEXT,
    claimed_by TEXT,
    claimed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
