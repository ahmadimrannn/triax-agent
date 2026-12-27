-- Store connector settings, encrypted keys, and call history by tenant.
CREATE TABLE IF NOT EXISTS connector_tenant_keys (
    tenant_id UUID PRIMARY KEY REFERENCES tenants(id),
    encrypted_key BYTEA NOT NULL
);

CREATE TABLE IF NOT EXISTS connector_configs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id),
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    config JSONB NOT NULL DEFAULT '{}'::jsonb,
    encrypted_secret BYTEA,
    allowed_fields TEXT[] NOT NULL DEFAULT '{}',
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, name)
);

CREATE TABLE IF NOT EXISTS connector_call_audit (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id UUID NOT NULL,
    ticket_id UUID,
    connector_id UUID NOT NULL,
    redacted_inputs JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL,
    latency_ms DOUBLE PRECISION NOT NULL,
    response_bytes INTEGER NOT NULL DEFAULT 0,
    hold_reason TEXT,
    error_code TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, connector_id) REFERENCES connector_configs (tenant_id, id)
);

CREATE INDEX IF NOT EXISTS connector_call_audit_health_idx
    ON connector_call_audit (tenant_id, connector_id, created_at DESC);

CREATE TABLE IF NOT EXISTS connector_runtime_state (
    tenant_id UUID NOT NULL,
    connector_id UUID NOT NULL,
    failures INTEGER NOT NULL DEFAULT 0,
    generation BIGINT NOT NULL DEFAULT 0,
    open_until TIMESTAMPTZ,
    probe_until TIMESTAMPTZ,
    window_started TIMESTAMPTZ NOT NULL DEFAULT now(),
    window_calls INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (tenant_id, connector_id),
    FOREIGN KEY (tenant_id, connector_id) REFERENCES connector_configs (tenant_id, id)
);
