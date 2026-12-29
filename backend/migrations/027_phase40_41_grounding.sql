ALTER TABLE tickets
    ADD COLUMN IF NOT EXISTS tool_facts jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS tool_facts_turn_id uuid,
    ADD COLUMN IF NOT EXISTS tool_facts_turn_revision integer,
    ADD COLUMN IF NOT EXISTS needs_human_decision boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS human_decision_reason text,
    ADD COLUMN IF NOT EXISTS gate_reasons jsonb NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE proposals
    ADD COLUMN IF NOT EXISTS tool_citations jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS category_autonomy text,
    ADD COLUMN IF NOT EXISTS shadow_category text,
    ADD COLUMN IF NOT EXISTS shadow_compared_at timestamptz;

UPDATE tenants SET config = coalesce(config, '{}'::jsonb)
    || CASE WHEN coalesce(config, '{}'::jsonb) ? 'intent_connector_map' THEN '{}'::jsonb ELSE
        '{"intent_connector_map":{"order_status":["shopify","shipping","stripe"],"billing":["stripe"]}}'::jsonb END
    || CASE WHEN coalesce(config, '{}'::jsonb) ? 'category_autonomy' THEN '{}'::jsonb ELSE '{"category_autonomy":{}}'::jsonb END
    || CASE WHEN coalesce(config, '{}'::jsonb) ? 'late_after_days' THEN '{}'::jsonb ELSE '{"late_after_days":3}'::jsonb END;

UPDATE tenants SET config = jsonb_set(config, '{categories}', (config->'categories') || '["order_status"]'::jsonb)
WHERE jsonb_typeof(config->'categories') = 'array' AND NOT (config->'categories' ? 'order_status');
