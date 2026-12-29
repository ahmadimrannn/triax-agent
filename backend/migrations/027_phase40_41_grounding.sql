ALTER TABLE tickets
    ADD COLUMN IF NOT EXISTS tool_facts jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS needs_human_decision boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS human_decision_reason text;

ALTER TABLE proposals
    ADD COLUMN IF NOT EXISTS tool_citations jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS category_autonomy text;
