-- Phase 2: Index for Slack team_id lookup on active integrations

CREATE INDEX IF NOT EXISTS idx_integrations_provider_external_account
    ON integrations (provider, external_account_id)
    WHERE status = 'active';
