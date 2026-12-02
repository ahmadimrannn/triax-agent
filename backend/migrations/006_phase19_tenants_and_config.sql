-- Phase 19: Real tenant model with slug, status, and per-tenant config JSONB

ALTER TABLE tenants
    ADD COLUMN IF NOT EXISTS slug TEXT,
    ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'active',
    ADD COLUMN IF NOT EXISTS config JSONB NOT NULL DEFAULT '{}'::jsonb;

UPDATE tenants
SET slug = COALESCE(slug, lower(regexp_replace(name, '[^a-zA-Z0-9]+', '-', 'g')) || '-' || substr(id::text, 1, 8))
WHERE slug IS NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'uq_tenants_slug'
    ) THEN
        ALTER TABLE tenants ADD CONSTRAINT uq_tenants_slug UNIQUE (slug);
    END IF;
END $$;
