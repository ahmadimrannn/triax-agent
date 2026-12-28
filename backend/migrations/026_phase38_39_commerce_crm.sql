-- Add provider health and snapshots without changing existing connector credentials.
ALTER TABLE connector_configs ADD COLUMN IF NOT EXISTS health TEXT NOT NULL DEFAULT 'unhealthy'
    CHECK (health IN ('healthy', 'degraded', 'unhealthy'));
ALTER TABLE connector_configs ADD COLUMN IF NOT EXISTS health_checked_at TIMESTAMPTZ;
ALTER TABLE connector_configs ADD COLUMN IF NOT EXISTS has_full_history BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS order_snapshot JSONB;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS connector_hold_reason TEXT;
ALTER TABLE tickets DROP CONSTRAINT IF EXISTS tickets_status_check;
ALTER TABLE tickets ADD CONSTRAINT tickets_status_check CHECK (status IN (
    'open', 'draft_pending', 'resolved', 'partially_resolved', 'needs_human_reply',
    'failed', 'send_failed', 'ignored', 'ignored_spam', 'held_connector'
));

CREATE UNIQUE INDEX IF NOT EXISTS tickets_tenant_id_id_idx ON tickets (tenant_id, id);

-- A claim persists before the network call. Uncertain outcomes require review.
CREATE TABLE IF NOT EXISTS crm_writebacks (
    tenant_id UUID NOT NULL,
    ticket_id UUID NOT NULL,
    connector_id UUID NOT NULL,
    status TEXT NOT NULL DEFAULT 'claimed' CHECK (status IN ('claimed', 'sent', 'retryable', 'uncertain', 'dead_letter')),
    note_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticket_id, connector_id),
    FOREIGN KEY (tenant_id, connector_id) REFERENCES connector_configs (tenant_id, id),
    FOREIGN KEY (tenant_id, ticket_id) REFERENCES tickets (tenant_id, id) ON DELETE CASCADE
);
