-- Phase 28: Automated eval regression runs on config or doc changes

CREATE TABLE IF NOT EXISTS eval_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    trigger_type TEXT NOT NULL,
    candidate_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    baseline_correct INTEGER NOT NULL DEFAULT 0,
    candidate_correct INTEGER NOT NULL DEFAULT 0,
    candidate_partial INTEGER NOT NULL DEFAULT 0,
    candidate_wrong INTEGER NOT NULL DEFAULT 0,
    passed BOOLEAN NOT NULL DEFAULT true,
    details JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_eval_runs_tenant_id ON eval_runs (tenant_id, created_at DESC);
