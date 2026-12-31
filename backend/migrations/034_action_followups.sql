CREATE TABLE action_followup_turns (
    tenant_id UUID NOT NULL,
    action_id UUID NOT NULL,
    ticket_id UUID NOT NULL,
    turn_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, action_id),
    FOREIGN KEY (tenant_id, action_id) REFERENCES action_proposals (tenant_id, id),
    FOREIGN KEY (ticket_id, turn_id) REFERENCES conversation_turns (ticket_id, id)
);

ALTER TABLE action_proposals ADD COLUMN claimed_at TIMESTAMPTZ;
