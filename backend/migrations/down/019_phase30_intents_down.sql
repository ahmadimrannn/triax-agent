-- Phase 30 down migration: remove intent fields, templates, config keys, and reviewer notes.

-- Remove the new tenant insert trigger.
DROP TRIGGER IF EXISTS trg_seed_tenant_templates_phase30 ON tenants;

-- Remove the seed function.
DROP FUNCTION IF EXISTS seed_tenant_templates_phase30();

-- Remove the template table.
DROP TABLE IF EXISTS tenant_templates;

-- Remove the reviewer note column.
ALTER TABLE proposals
    DROP COLUMN IF EXISTS reviewer_note;

-- Remove the new issue columns.
ALTER TABLE ticket_issues
    DROP COLUMN IF EXISTS override_reason,
    DROP COLUMN IF EXISTS intent_overridden,
    DROP COLUMN IF EXISTS source_text,
    DROP COLUMN IF EXISTS smalltalk_kind,
    DROP COLUMN IF EXISTS intent;

-- Remove the new tenant config keys.
UPDATE tenants
SET config = config - 'scope_description' - 'smalltalk_auto_send' - 'extra_business_words';
