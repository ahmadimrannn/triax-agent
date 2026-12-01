-- Phase 15: HITL interrupt/resume support on tickets and proposals

ALTER TABLE tickets
    ADD COLUMN IF NOT EXISTS thread_id TEXT;

ALTER TABLE proposals
    ADD COLUMN IF NOT EXISTS decided_by TEXT,
    ADD COLUMN IF NOT EXISTS decided_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS decision_note TEXT;
