-- Phase 8: Ensure tickets has channel columns and unique constraint on (tenant_id, source, external_id)

ALTER TABLE tickets
    ADD COLUMN IF NOT EXISTS source TEXT,
    ADD COLUMN IF NOT EXISTS external_id TEXT,
    ADD COLUMN IF NOT EXISTS thread_ref TEXT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'uq_tickets_tenant_source_external_id'
    ) THEN
        ALTER TABLE tickets
            ADD CONSTRAINT uq_tickets_tenant_source_external_id
            UNIQUE (tenant_id, source, external_id);
    END IF;
END $$;
