CREATE TABLE action_control_events (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id),
    actor TEXT NOT NULL,
    actions_enabled BOOLEAN NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TRIGGER action_control_events_append_only BEFORE UPDATE OR DELETE ON action_control_events
    FOR EACH ROW EXECUTE FUNCTION forbid_action_event_mutation();
