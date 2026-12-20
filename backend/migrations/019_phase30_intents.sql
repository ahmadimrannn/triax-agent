-- Phase 30: issue intents, tenant social templates, tenant intent config, and reviewer notes.

-- Add intent fields to ticket issues.
ALTER TABLE ticket_issues
    -- Intent label for each issue.
    ADD COLUMN IF NOT EXISTS intent TEXT NOT NULL DEFAULT 'real_issue'
        CHECK (intent IN ('real_issue', 'smalltalk', 'thanks', 'unclear', 'out_of_scope')),
    -- Short social kind for smalltalk and thanks issues.
    ADD COLUMN IF NOT EXISTS smalltalk_kind TEXT
        CHECK (smalltalk_kind IS NULL OR smalltalk_kind IN ('greeting', 'how_are_you', 'thanks', 'goodbye', 'are_you_a_bot', 'other')),
    -- Exact customer words for this issue.
    ADD COLUMN IF NOT EXISTS source_text TEXT,
    -- True when the guard changed the intent.
    ADD COLUMN IF NOT EXISTS intent_overridden BOOLEAN NOT NULL DEFAULT false,
    -- Short code explaining a guard override.
    ADD COLUMN IF NOT EXISTS override_reason TEXT;

-- Add default intent config keys to every tenant config JSONB.
UPDATE tenants
SET config = jsonb_build_object(
        'scope_description', NULL,
        'smalltalk_auto_send', false,
        'extra_business_words', '[]'::jsonb
    ) || config
WHERE NOT (config ? 'scope_description')
   OR NOT (config ? 'smalltalk_auto_send')
   OR NOT (config ? 'extra_business_words');

-- Store tenant social and holding reply templates.
CREATE TABLE IF NOT EXISTS tenant_templates (
    -- Owning tenant.
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    -- Template kind.
    kind TEXT NOT NULL CHECK (kind IN ('greeting', 'how_are_you', 'thanks', 'goodbye', 'are_you_a_bot', 'out_of_scope', 'holding_reply')),
    -- Template language code.
    language TEXT NOT NULL DEFAULT 'en',
    -- Template body with optional placeholders.
    text TEXT NOT NULL,
    -- Creation timestamp.
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Update timestamp.
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- One template per tenant, kind, and language.
    CONSTRAINT uq_tenant_templates_tenant_kind_language UNIQUE (tenant_id, kind, language)
);

-- Fast lookup by tenant.
CREATE INDEX IF NOT EXISTS idx_tenant_templates_tenant
    ON tenant_templates (tenant_id);

-- Store structured reviewer notes on proposals, the same place drafts are stored.
ALTER TABLE proposals
    -- JSONB note for reviewers.
    ADD COLUMN IF NOT EXISTS reviewer_note JSONB;

-- Seed default templates for all existing tenants.
INSERT INTO tenant_templates (tenant_id, kind, language, text)
SELECT t.id, v.kind, 'en', v.text
FROM tenants t
CROSS JOIN (
    VALUES
        ('greeting', 'Thanks for reaching out! How can I help you today?'),
        ('how_are_you', 'I am doing well, thanks for asking. How can I help you today?'),
        ('thanks', 'You are welcome! I am glad I could help.'),
        ('goodbye', 'Goodbye, and take care!'),
        ('are_you_a_bot', 'I am an AI assistant. A person from the team can step in whenever you need.'),
        ('out_of_scope', 'I can only help with questions about our products and services. Please contact our team if you need something else.'),
        ('holding_reply', 'Thanks for your message. A team member can review this request and follow up with you directly.')
) AS v(kind, text)
ON CONFLICT (tenant_id, kind, language) DO NOTHING;

-- Seed default templates automatically for new tenants.
CREATE OR REPLACE FUNCTION seed_tenant_templates_phase30()
RETURNS TRIGGER AS $$
BEGIN
    -- Insert one default row per template kind.
    INSERT INTO tenant_templates (tenant_id, kind, language, text)
    VALUES
        (NEW.id, 'greeting', 'en', 'Thanks for reaching out! How can I help you today?'),
        (NEW.id, 'how_are_you', 'en', 'I am doing well, thanks for asking. How can I help you today?'),
        (NEW.id, 'thanks', 'en', 'You are welcome! I am glad I could help.'),
        (NEW.id, 'goodbye', 'en', 'Goodbye, and take care!'),
        (NEW.id, 'are_you_a_bot', 'en', 'I am an AI assistant. A person from the team can step in whenever you need.'),
        (NEW.id, 'out_of_scope', 'en', 'I can only help with questions about our products and services. Please contact our team if you need something else.'),
        (NEW.id, 'holding_reply', 'en', 'Thanks for your message. A team member can review this request and follow up with you directly.')
    -- Ignore duplicates on retry.
    ON CONFLICT (tenant_id, kind, language) DO NOTHING;
    -- Return the new tenant row.
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Replace old trigger if it exists.
DROP TRIGGER IF EXISTS trg_seed_tenant_templates_phase30 ON tenants;

-- Run the seed function after each tenant insert.
CREATE TRIGGER trg_seed_tenant_templates_phase30
AFTER INSERT ON tenants
FOR EACH ROW EXECUTE FUNCTION seed_tenant_templates_phase30();
