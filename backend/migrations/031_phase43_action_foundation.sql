ALTER TABLE connector_configs ADD COLUMN write_enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE connector_configs ADD COLUMN write_secret BYTEA;
ALTER TABLE connector_configs ADD COLUMN invoice_write_enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE connector_configs ADD COLUMN invoice_write_secret BYTEA;
ALTER TABLE tenants ADD COLUMN actions_enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE tenant_admins ADD CONSTRAINT tenant_admins_tenant_id_id_unique UNIQUE (tenant_id, id);
ALTER TABLE procedure_runs ADD CONSTRAINT procedure_runs_tenant_id_id_ticket_unique UNIQUE (tenant_id, id, ticket_id);

CREATE TABLE action_policies (
    tenant_id UUID NOT NULL REFERENCES tenants(id),
    action_type TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT FALSE,
    reviewer_cap_cents BIGINT NOT NULL DEFAULT 0 CHECK (reviewer_cap_cents >= 0),
    max_per_customer_per_day INTEGER NOT NULL DEFAULT 0 CHECK (max_per_customer_per_day >= 0),
    PRIMARY KEY (tenant_id, action_type)
);

CREATE TABLE action_proposals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id UUID NOT NULL REFERENCES tenants(id),
    ticket_id UUID NOT NULL,
    run_id UUID NOT NULL,
    step_id TEXT NOT NULL,
    connector TEXT NOT NULL,
    action_type TEXT NOT NULL,
    params_json JSONB NOT NULL,
    params_hash TEXT NOT NULL CHECK (params_hash ~ '^[0-9a-f]{64}$'),
    plain_text TEXT NOT NULL,
    amount_cents BIGINT CHECK (amount_cents IS NULL OR amount_cents > 0),
    currency TEXT CHECK (currency IS NULL OR currency ~ '^[A-Z]{3}$'),
    customer_key TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'approved', 'executing', 'succeeded', 'failed', 'needs_check', 'rejected', 'expired', 'blocked_by_kill_switch')),
    idempotency_key TEXT NOT NULL UNIQUE,
    created_by TEXT NOT NULL DEFAULT 'system',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL DEFAULT now() + interval '24 hours',
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, ticket_id) REFERENCES tickets (tenant_id, id),
    FOREIGN KEY (tenant_id, run_id, ticket_id) REFERENCES procedure_runs (tenant_id, id, ticket_id),
    CHECK ((connector = 'stripe' AND action_type IN ('refund_order', 'resend_invoice')) OR
           (connector = 'shopify' AND action_type IN ('cancel_order', 'update_shipping_address'))),
    CHECK (action_type <> 'refund_order' OR
           (amount_cents IS NOT NULL AND currency IS NOT NULL AND
            COALESCE(params_json->'amount_cents' = to_jsonb(amount_cents), FALSE) AND
            COALESCE(params_json->>'currency' = currency, FALSE))),
    CHECK (idempotency_key = 'triax-action-' || id::text)
);

CREATE TABLE action_approvals (
    tenant_id UUID NOT NULL,
    proposal_id UUID NOT NULL,
    approver_user_id UUID NOT NULL,
    approver_role TEXT NOT NULL CHECK (approver_role IN ('reviewer', 'admin', 'owner')),
    hash_seen TEXT NOT NULL CHECK (hash_seen ~ '^[0-9a-f]{64}$'),
    approved_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    used_at TIMESTAMPTZ,
    PRIMARY KEY (tenant_id, proposal_id),
    FOREIGN KEY (tenant_id, proposal_id) REFERENCES action_proposals (tenant_id, id),
    FOREIGN KEY (tenant_id, approver_user_id) REFERENCES tenant_admins (tenant_id, id)
);

CREATE FUNCTION protect_action_proposal_fields() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.tenant_id, NEW.ticket_id, NEW.run_id, NEW.step_id, NEW.connector, NEW.action_type,
        NEW.params_json, NEW.params_hash, NEW.plain_text, NEW.amount_cents, NEW.currency,
        NEW.customer_key, NEW.idempotency_key, NEW.created_by, NEW.created_at, NEW.expires_at)
       IS DISTINCT FROM
       (OLD.tenant_id, OLD.ticket_id, OLD.run_id, OLD.step_id, OLD.connector, OLD.action_type,
        OLD.params_json, OLD.params_hash, OLD.plain_text, OLD.amount_cents, OLD.currency,
        OLD.customer_key, OLD.idempotency_key, OLD.created_by, OLD.created_at, OLD.expires_at) THEN
        RAISE EXCEPTION 'Action proposal parameters are immutable';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER action_proposals_immutable BEFORE UPDATE ON action_proposals
    FOR EACH ROW EXECUTE FUNCTION protect_action_proposal_fields();

CREATE FUNCTION protect_action_approval_fields() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.tenant_id, NEW.proposal_id, NEW.approver_user_id, NEW.approver_role, NEW.hash_seen, NEW.approved_at)
       IS DISTINCT FROM
       (OLD.tenant_id, OLD.proposal_id, OLD.approver_user_id, OLD.approver_role, OLD.hash_seen, OLD.approved_at)
       OR (OLD.used_at IS NOT NULL AND NEW.used_at IS DISTINCT FROM OLD.used_at) THEN
        RAISE EXCEPTION 'Action approval is immutable and single-use';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER action_approvals_immutable BEFORE UPDATE ON action_approvals
    FOR EACH ROW EXECUTE FUNCTION protect_action_approval_fields();

CREATE TABLE action_customer_daily_counters (
    tenant_id UUID NOT NULL REFERENCES tenants(id),
    action_type TEXT NOT NULL,
    customer_key TEXT NOT NULL,
    day_utc DATE NOT NULL,
    count INTEGER NOT NULL DEFAULT 0 CHECK (count >= 0),
    PRIMARY KEY (tenant_id, action_type, customer_key, day_utc)
);

CREATE TABLE action_events (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id UUID NOT NULL,
    action_id UUID NOT NULL,
    ticket_id UUID NOT NULL,
    run_id UUID NOT NULL,
    step_id TEXT NOT NULL,
    actor TEXT NOT NULL,
    event TEXT NOT NULL,
    params_hash TEXT NOT NULL,
    params_snapshot JSONB NOT NULL,
    result_summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    outside_object_ids JSONB NOT NULL DEFAULT '{}'::jsonb,
    request_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, action_id) REFERENCES action_proposals (tenant_id, id)
);

CREATE FUNCTION forbid_action_event_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Action events are append-only';
END;
$$;
CREATE TRIGGER action_events_append_only BEFORE UPDATE OR DELETE ON action_events
    FOR EACH ROW EXECUTE FUNCTION forbid_action_event_mutation();

CREATE FUNCTION verify_action_event_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM action_proposals p WHERE p.tenant_id = NEW.tenant_id
        AND p.id = NEW.action_id AND p.ticket_id = NEW.ticket_id AND p.run_id = NEW.run_id
        AND p.step_id = NEW.step_id AND p.params_hash = NEW.params_hash AND p.params_json = NEW.params_snapshot) THEN
        RAISE EXCEPTION 'Action event does not match proposal';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER action_events_match_proposal BEFORE INSERT ON action_events
    FOR EACH ROW EXECUTE FUNCTION verify_action_event_snapshot();

CREATE FUNCTION record_action_proposal_created() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO action_events (tenant_id, action_id, ticket_id, run_id, step_id, actor, event,
                               params_hash, params_snapshot)
    VALUES (NEW.tenant_id, NEW.id, NEW.ticket_id, NEW.run_id, NEW.step_id, NEW.created_by, 'proposed',
            NEW.params_hash, NEW.params_json);
    RETURN NEW;
END;
$$;
CREATE TRIGGER action_proposal_created AFTER INSERT ON action_proposals
    FOR EACH ROW EXECUTE FUNCTION record_action_proposal_created();
