CREATE TABLE procedures (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (name <> ''),
    trigger_intent TEXT NOT NULL CHECK (trigger_intent <> ''),
    trigger_keywords TEXT[] NOT NULL CHECK (cardinality(trigger_keywords) > 0),
    allowed_categories TEXT[] NOT NULL CHECK (cardinality(allowed_categories) > 0),
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, id, trigger_intent)
);

CREATE TABLE procedure_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    procedure_id UUID NOT NULL,
    trigger_intent TEXT NOT NULL,
    version_number INTEGER NOT NULL CHECK (version_number > 0),
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'archived', 'stopped')),
    definition_json JSONB NOT NULL,
    definition_hash TEXT NOT NULL,
    created_by TEXT NOT NULL,
    published_by TEXT,
    published_at TIMESTAMPTZ,
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, procedure_id, version_number),
    FOREIGN KEY (tenant_id, procedure_id, trigger_intent) REFERENCES procedures (tenant_id, id, trigger_intent),
    CHECK (status <> 'published' OR (published_at IS NOT NULL AND published_by IS NOT NULL))
);

CREATE UNIQUE INDEX procedure_one_published_intent ON procedure_versions (tenant_id, trigger_intent) WHERE status = 'published';

CREATE FUNCTION protect_published_procedure_definition() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.published_at IS NOT NULL AND (
        NEW.definition_json IS DISTINCT FROM OLD.definition_json OR
        NEW.definition_hash IS DISTINCT FROM OLD.definition_hash OR
        NEW.tenant_id IS DISTINCT FROM OLD.tenant_id OR
        NEW.procedure_id IS DISTINCT FROM OLD.procedure_id OR
        NEW.trigger_intent IS DISTINCT FROM OLD.trigger_intent OR
        NEW.version_number IS DISTINCT FROM OLD.version_number OR
        NEW.published_by IS DISTINCT FROM OLD.published_by OR
        NEW.published_at IS DISTINCT FROM OLD.published_at
    ) THEN
        RAISE EXCEPTION 'Published procedure definitions are immutable';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER procedure_definition_immutable BEFORE UPDATE ON procedure_versions
    FOR EACH ROW EXECUTE FUNCTION protect_published_procedure_definition();

CREATE TABLE procedure_simulations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    procedure_version_id UUID NOT NULL,
    name TEXT NOT NULL,
    customer_fixture_json JSONB NOT NULL,
    tool_results_fixture_json JSONB NOT NULL,
    expected_json JSONB NOT NULL,
    created_by TEXT NOT NULL,
    UNIQUE (tenant_id, id, procedure_version_id),
    FOREIGN KEY (tenant_id, procedure_version_id) REFERENCES procedure_versions (tenant_id, id) ON DELETE CASCADE
);

CREATE TABLE procedure_simulation_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    version_id UUID NOT NULL,
    simulation_id UUID NOT NULL,
    passed BOOLEAN NOT NULL,
    diff_json JSONB NOT NULL,
    ran_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, simulation_id, version_id) REFERENCES procedure_simulations (tenant_id, id, procedure_version_id) ON DELETE CASCADE
);

CREATE TABLE procedure_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL,
    ticket_id UUID NOT NULL,
    issue_id TEXT NOT NULL,
    procedure_version_id UUID NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running', 'waiting_customer', 'waiting_approval', 'done', 'handed_off', 'expired', 'failed')),
    current_step_id TEXT NOT NULL,
    vars_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    attempts_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    deadline_at TIMESTAMPTZ,
    lease_id UUID,
    lease_until TIMESTAMPTZ,
    thread_id TEXT NOT NULL,
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, ticket_id) REFERENCES tickets (tenant_id, id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, procedure_version_id) REFERENCES procedure_versions (tenant_id, id)
);

CREATE INDEX procedure_runs_resume_idx ON procedure_runs (tenant_id, thread_id, status);
CREATE UNIQUE INDEX procedure_runs_delivery_issue_idx ON procedure_runs (tenant_id, ticket_id, thread_id, issue_id);

CREATE TABLE procedure_routing_events (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id UUID NOT NULL,
    ticket_id UUID NOT NULL,
    thread_id TEXT NOT NULL,
    issue_id TEXT NOT NULL,
    accepted BOOLEAN NOT NULL,
    reason TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, ticket_id) REFERENCES tickets (tenant_id, id) ON DELETE CASCADE
);
CREATE INDEX procedure_routing_events_ticket_idx ON procedure_routing_events (tenant_id, ticket_id, created_at);

CREATE TABLE procedure_run_steps (
    tenant_id UUID NOT NULL,
    run_id UUID NOT NULL,
    seq INTEGER NOT NULL CHECK (seq > 0 AND seq <= 50),
    step_id TEXT NOT NULL,
    step_type TEXT NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    ended_at TIMESTAMPTZ,
    outcome TEXT,
    branch_taken TEXT,
    inputs_summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    outputs_summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    error TEXT,
    is_test_run BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (tenant_id, run_id, seq),
    FOREIGN KEY (tenant_id, run_id) REFERENCES procedure_runs (tenant_id, id) ON DELETE CASCADE
);

CREATE TABLE procedure_handoffs (
    tenant_id UUID NOT NULL,
    run_id UUID NOT NULL,
    reason_code TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    trace_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, run_id),
    FOREIGN KEY (tenant_id, run_id) REFERENCES procedure_runs (tenant_id, id) ON DELETE CASCADE
);
