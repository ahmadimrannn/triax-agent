-- Add provider health and snapshots without changing existing connector credentials.
ALTER TABLE connector_configs ADD COLUMN IF NOT EXISTS health TEXT NOT NULL DEFAULT 'unhealthy'
    CHECK (health IN ('healthy', 'degraded', 'unhealthy'));
ALTER TABLE connector_configs ADD COLUMN IF NOT EXISTS health_checked_at TIMESTAMPTZ;
ALTER TABLE connector_configs ADD COLUMN IF NOT EXISTS health_generation BIGINT NOT NULL DEFAULT 0;
ALTER TABLE connector_configs ADD COLUMN IF NOT EXISTS has_full_history BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS order_snapshot JSONB;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS crm_context JSONB;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS connector_hold_reason TEXT;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS connector_hold_id UUID;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS connector_recovery_attempts INTEGER NOT NULL DEFAULT 0;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS connector_recovery_window_started TIMESTAMPTZ;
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
    claim_token UUID NOT NULL DEFAULT gen_random_uuid(),
    note_id TEXT,
    reconciled_by UUID,
    reconciled_at TIMESTAMPTZ,
    reconciliation TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (ticket_id, connector_id),
    FOREIGN KEY (tenant_id, connector_id) REFERENCES connector_configs (tenant_id, id),
    FOREIGN KEY (tenant_id, ticket_id) REFERENCES tickets (tenant_id, id) ON DELETE CASCADE
);

ALTER TABLE oauth_states DROP CONSTRAINT IF EXISTS oauth_states_provider_check;
ALTER TABLE oauth_states ADD CONSTRAINT oauth_states_provider_check
    CHECK (provider IN ('gmail', 'slack', 'shopify', 'hubspot'));
ALTER TABLE oauth_states ADD COLUMN IF NOT EXISTS connector_id UUID;
ALTER TABLE oauth_states ADD COLUMN IF NOT EXISTS context JSONB NOT NULL DEFAULT '{}'::jsonb;

CREATE TABLE IF NOT EXISTS crm_vip_cache (
    tenant_id UUID NOT NULL,
    customer_id UUID NOT NULL,
    connector_id UUID NOT NULL,
    vip BOOLEAN NOT NULL,
    rules_hash TEXT NOT NULL,
    reasons JSONB NOT NULL DEFAULT '[]'::jsonb,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, customer_id, connector_id),
    FOREIGN KEY (tenant_id, customer_id) REFERENCES customers (tenant_id, id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, connector_id) REFERENCES connector_configs (tenant_id, id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS tracking_cache (
    tenant_id UUID NOT NULL,
    connector_id UUID NOT NULL,
    shipment_key TEXT NOT NULL,
    status TEXT NOT NULL,
    estimated_arrival TEXT NOT NULL DEFAULT 'unknown',
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ,
    PRIMARY KEY (tenant_id, connector_id, shipment_key),
    FOREIGN KEY (tenant_id, connector_id) REFERENCES connector_configs (tenant_id, id) ON DELETE CASCADE
);
