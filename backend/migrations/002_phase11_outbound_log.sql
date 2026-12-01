-- Phase 11: Outbound message log (one row per customer-facing send)

CREATE TABLE IF NOT EXISTS outbound_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id UUID NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    message_id TEXT NOT NULL,
    sent_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_outbound_log_ticket_id ON outbound_log (ticket_id);
