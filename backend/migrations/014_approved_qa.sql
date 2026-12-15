-- Step 3A: Approved human answers table for optional retrieval reuse

CREATE TABLE IF NOT EXISTS approved_qa (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id),
    question_summary TEXT NOT NULL,
    approved_answer TEXT NOT NULL,
    embedding vector(384) NOT NULL,
    source_proposal_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_approved_qa_tenant
    ON approved_qa (tenant_id);
