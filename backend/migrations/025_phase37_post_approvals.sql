-- Keep each reviewed POST request single use and tenant scoped.
CREATE TABLE IF NOT EXISTS connector_post_approvals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    connector_id UUID NOT NULL,
    ticket_id UUID NOT NULL,
    customer_id UUID NOT NULL,
    operation TEXT NOT NULL DEFAULT '',
    fingerprint BYTEA NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'claimed', 'succeeded', 'uncertain')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL DEFAULT now() + INTERVAL '5 minutes',
    claimed_at TIMESTAMPTZ,
    claimed_by TEXT,
    FOREIGN KEY (tenant_id, connector_id) REFERENCES connector_configs (tenant_id, id)
);
CREATE INDEX IF NOT EXISTS connector_post_approvals_tenant_ticket_idx
    ON connector_post_approvals (tenant_id, ticket_id, created_at DESC);
