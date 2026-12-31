-- Durable Slack notification outbox. A post with an uncertain result is not reposted.
CREATE TABLE action_slack_messages (
    tenant_id UUID NOT NULL, action_id UUID NOT NULL, integration_id UUID NOT NULL,
    channel_id TEXT NOT NULL, message_ts TEXT,
    state TEXT NOT NULL CHECK (state IN ('posting', 'posted', 'uncertain')),
    PRIMARY KEY (tenant_id, action_id),
    FOREIGN KEY (tenant_id, action_id) REFERENCES action_proposals (tenant_id, id)
);

CREATE FUNCTION enqueue_action_slack_refresh() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO jobs (tenant_id, job_type, idempotency_key, payload, status, max_attempts)
    SELECT NEW.tenant_id, 'action_slack_refresh', 'action-slack-event:' || NEW.id::text,
           jsonb_build_object('action_id', NEW.action_id::text), 'pending', 3
    FROM tenants WHERE id = NEW.tenant_id AND status = 'active'
    ON CONFLICT (tenant_id, idempotency_key) DO NOTHING;
    RETURN NEW;
END;
$$;
CREATE TRIGGER action_event_slack_refresh AFTER INSERT ON action_events
    FOR EACH ROW EXECUTE FUNCTION enqueue_action_slack_refresh();

-- Pending proposals created before deployment should also get a notification.
INSERT INTO jobs (tenant_id, job_type, idempotency_key, payload, status, max_attempts)
SELECT a.tenant_id, 'action_slack_refresh', 'action-slack-bootstrap:' || a.id::text,
       jsonb_build_object('action_id', a.id::text), 'pending', 3
FROM action_proposals a JOIN tenants t ON t.id = a.tenant_id AND t.status = 'active'
WHERE a.status = 'proposed' AND a.expires_at > now()
ON CONFLICT (tenant_id, idempotency_key) DO NOTHING;
