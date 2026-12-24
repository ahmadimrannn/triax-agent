ALTER TABLE tickets DROP CONSTRAINT IF EXISTS tickets_status_check;
ALTER TABLE tickets ADD CONSTRAINT tickets_status_check CHECK (status IN (
    'open', 'draft_pending', 'resolved', 'partially_resolved', 'needs_human_reply',
    'failed', 'send_failed', 'ignored', 'ignored_spam'
));

ALTER TABLE tickets
    ADD COLUMN IF NOT EXISTS intake_key TEXT,
    ADD COLUMN IF NOT EXISTS intake_safety JSONB,
    ADD COLUMN IF NOT EXISTS safety_conversation TEXT,
    ADD COLUMN IF NOT EXISTS safety_sender TEXT,
    ADD COLUMN IF NOT EXISTS safety_message_ref TEXT,
    ADD COLUMN IF NOT EXISTS safety_source_scope TEXT,
    ADD COLUMN IF NOT EXISTS intake_lease_until TIMESTAMPTZ;

CREATE UNIQUE INDEX IF NOT EXISTS tickets_intake_key_idx
    ON tickets (tenant_id, intake_key) WHERE intake_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS tickets_safety_contacts_idx
    ON tickets (tenant_id, safety_source_scope, safety_conversation, safety_sender)
    WHERE safety_conversation IS NOT NULL;
CREATE INDEX IF NOT EXISTS tickets_safety_reference_idx
    ON tickets (tenant_id, safety_source_scope, safety_message_ref)
    WHERE safety_message_ref IS NOT NULL;

CREATE TABLE IF NOT EXISTS inbound_safety_buckets (
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    bucket TEXT NOT NULL,
    tokens DOUBLE PRECISION NOT NULL CHECK (tokens >= 0),
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (tenant_id, bucket)
);
CREATE INDEX IF NOT EXISTS inbound_safety_buckets_updated_idx ON inbound_safety_buckets (updated_at);

-- This records a single provider attempt, separately from a human's approval claim.
CREATE TABLE IF NOT EXISTS safety_send_attempts (
    ticket_id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    source_scope TEXT NOT NULL,
    conversation TEXT NOT NULL,
    reply_day DATE NOT NULL,
    UNIQUE (tenant_id, source_scope, conversation, reply_day)
);
-- Retain the daily cap if an operator deletes the ticket after delivery.
ALTER TABLE safety_send_attempts DROP CONSTRAINT IF EXISTS safety_send_attempts_ticket_id_fkey;
