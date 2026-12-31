-- Keep the UTC reservation day so a definite failure can release the right counter.
ALTER TABLE action_proposals ADD COLUMN counter_day DATE;
ALTER TABLE action_proposals ADD COLUMN provider_attempt_started_at TIMESTAMPTZ;
CREATE UNIQUE INDEX action_one_proposal_per_run_step ON action_proposals (tenant_id, run_id, step_id);
