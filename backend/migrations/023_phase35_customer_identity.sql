CREATE TABLE IF NOT EXISTS customers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id),
    display_name TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    merged_into_id UUID,
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, merged_into_id) REFERENCES customers (tenant_id, id),
    CHECK (merged_into_id IS NULL OR merged_into_id <> id)
);

CREATE TABLE IF NOT EXISTS customer_identifiers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    customer_id UUID NOT NULL,
    type TEXT NOT NULL CHECK (type IN ('email', 'phone', 'slack_id', 'external_id')),
    system TEXT NOT NULL DEFAULT '',
    value TEXT NOT NULL CHECK (value <> ''),
    first_seen_delivery TEXT,
    FOREIGN KEY (tenant_id, customer_id) REFERENCES customers (tenant_id, id),
    CHECK ((type = 'external_id' AND system <> '') OR (type <> 'external_id' AND system = '')),
    UNIQUE (tenant_id, type, system, value)
);

CREATE TABLE IF NOT EXISTS customer_merges (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    source_id UUID NOT NULL,
    target_id UUID NOT NULL,
    merged_by TEXT NOT NULL,
    merged_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    moved_identifiers INTEGER NOT NULL,
    moved_tickets INTEGER NOT NULL,
    FOREIGN KEY (tenant_id, source_id) REFERENCES customers (tenant_id, id),
    FOREIGN KEY (tenant_id, target_id) REFERENCES customers (tenant_id, id)
);

ALTER TABLE tickets ADD COLUMN IF NOT EXISTS customer_id UUID;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS identity_level TEXT NOT NULL DEFAULT 'unverified'
    CHECK (identity_level IN ('verified', 'unverified'));
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS identity_source TEXT;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS identity_reason TEXT;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'tickets'::regclass AND conname = 'tickets_customer_tenant_fk') THEN
        ALTER TABLE tickets ADD CONSTRAINT tickets_customer_tenant_fk
            FOREIGN KEY (tenant_id, customer_id) REFERENCES customers (tenant_id, id);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS customer_identifiers_customer_idx ON customer_identifiers (tenant_id, customer_id);
CREATE INDEX IF NOT EXISTS tickets_customer_idx ON tickets (tenant_id, customer_id, created_at DESC);
