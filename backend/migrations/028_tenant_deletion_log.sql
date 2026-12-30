-- Audit record survives deletion and stores no message content or personal details.
CREATE TABLE IF NOT EXISTS tenant_deletion_log (
    tenant_id UUID PRIMARY KEY,
    requested_by_role TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ,
    status TEXT NOT NULL,
    store_counts JSONB NOT NULL DEFAULT '{}'::jsonb,
    sending_seen_after_drain BOOLEAN NOT NULL DEFAULT false
);
