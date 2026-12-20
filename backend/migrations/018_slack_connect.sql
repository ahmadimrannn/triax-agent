-- Slack connect flow: integration statuses, ticket source fields, oauth states,
-- inbound dedupe per integration, and review message tracking.

-- Integration connection timestamps and spec status values.
ALTER TABLE integrations
    ADD COLUMN IF NOT EXISTS connected_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS disconnected_at TIMESTAMPTZ;

ALTER TABLE integrations DROP CONSTRAINT IF EXISTS integrations_status_check;
ALTER TABLE integrations ADD CONSTRAINT integrations_status_check
    CHECK (status IN ('active', 'disconnected', 'needs_reauth'));

-- One active workspace (provider + external account id) per provider.
DROP INDEX IF EXISTS integrations_provider_account_uniq;
DROP INDEX IF EXISTS idx_integrations_provider_external_account;
CREATE UNIQUE INDEX IF NOT EXISTS uq_integrations_provider_external_active
    ON integrations (provider, external_account_id)
    WHERE status = 'active';

-- Tickets: send_failed status and source metadata (channel id/name, Slack user id).
ALTER TABLE tickets DROP CONSTRAINT IF EXISTS tickets_status_check;
ALTER TABLE tickets ADD CONSTRAINT tickets_status_check
    CHECK (status IN (
        'open', 'draft_pending', 'resolved', 'partially_resolved',
        'needs_human_reply', 'failed', 'send_failed'
    ));

ALTER TABLE tickets
    ADD COLUMN IF NOT EXISTS source_meta JSONB NOT NULL DEFAULT '{}'::jsonb;

-- Signed OAuth state nonces, consumed once atomically.
-- repo already ships an oauth_states(nonce, tenant_id, provider, expires_at, used_at, created_at) table.
CREATE TABLE IF NOT EXISTS oauth_states (
    nonce TEXT PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    provider TEXT NOT NULL DEFAULT 'slack' CHECK (provider IN ('gmail', 'slack')),
    admin_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ
);

ALTER TABLE oauth_states
    ADD COLUMN IF NOT EXISTS admin_id UUID;

CREATE INDEX IF NOT EXISTS idx_oauth_states_expires_at
    ON oauth_states (expires_at);

-- Inbound dedupe rows scoped per integration (generic so Gmail can use it later).
ALTER TABLE inbound_events
    ADD COLUMN IF NOT EXISTS integration_id UUID REFERENCES integrations(id) ON DELETE CASCADE,
    ADD COLUMN IF NOT EXISTS dedupe_key TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS uq_inbound_events_integration_dedupe
    ON inbound_events (integration_id, dedupe_key)
    WHERE dedupe_key IS NOT NULL;

-- One review message per ticket, updated in place with chat.update.
CREATE TABLE IF NOT EXISTS slack_review_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id UUID NOT NULL UNIQUE REFERENCES tickets(id) ON DELETE CASCADE,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    integration_id UUID REFERENCES integrations(id) ON DELETE CASCADE,
    channel_id TEXT NOT NULL,
    message_ts TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_slack_review_messages_tenant_ticket
    ON slack_review_messages (tenant_id, ticket_id);
