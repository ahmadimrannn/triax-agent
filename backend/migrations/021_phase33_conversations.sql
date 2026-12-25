ALTER TABLE tickets
    ADD COLUMN IF NOT EXISTS conversation_current BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS previous_ticket_id UUID REFERENCES tickets(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS conversation_turns (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id UUID NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
    checkpoint_thread_id TEXT,
    processing_lease_until TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN (
        'open', 'draft_pending', 'needs_human_reply', 'sending', 'resolved',
        'waiting_on_customer', 'uncertain', 'failed'
    )),
    admission JSONB NOT NULL DEFAULT '{}'::jsonb,
    pending_question TEXT,
    required_field TEXT,
    draft_hash TEXT,
    review_lease_until TIMESTAMPTZ,
    trigger_message_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (ticket_id, id)
);

ALTER TABLE tickets ADD COLUMN IF NOT EXISTS active_turn_id UUID;

CREATE TABLE IF NOT EXISTS conversation_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id UUID NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    turn_id UUID,
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    direction TEXT NOT NULL CHECK (direction IN ('inbound', 'outbound')),
    sender_role TEXT NOT NULL CHECK (sender_role IN ('customer', 'staff', 'system')),
    sender TEXT,
    subject TEXT,
    body TEXT,
    source_scope TEXT,
    channel_id TEXT,
    provider_message_id TEXT,
    message_reference TEXT,
    sender_key TEXT,
    provider_timestamp TIMESTAMPTZ,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    admission JSONB NOT NULL DEFAULT '{}'::jsonb,
    legacy_key TEXT UNIQUE,
    FOREIGN KEY (ticket_id, turn_id) REFERENCES conversation_turns(ticket_id, id)
);

CREATE UNIQUE INDEX IF NOT EXISTS conversation_messages_delivery_idx
    ON conversation_messages (tenant_id, source_scope, COALESCE(channel_id, ''), provider_message_id)
    WHERE direction = 'inbound' AND source_scope IS NOT NULL AND provider_message_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS conversation_messages_outbound_idx
    ON conversation_messages (ticket_id, provider_message_id)
    WHERE direction = 'outbound' AND provider_message_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS conversation_messages_reference_idx
    ON conversation_messages (tenant_id, source_scope, message_reference)
    WHERE message_reference IS NOT NULL;

CREATE INDEX IF NOT EXISTS conversation_messages_transcript_idx
    ON conversation_messages (ticket_id, COALESCE(provider_timestamp, recorded_at), recorded_at, id);

CREATE TABLE IF NOT EXISTS conversation_turn_claims (
    turn_id UUID PRIMARY KEY REFERENCES conversation_turns(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL,
    final_message TEXT NOT NULL,
    final_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'claimed' CHECK (status IN ('claimed', 'sent', 'uncertain')),
    provider_message_id TEXT,
    delivery_route JSONB NOT NULL DEFAULT '{}'::jsonb,
    reconciliation JSONB,
    attempt_no SMALLINT NOT NULL DEFAULT 1 CHECK (attempt_no IN (1, 2)),
    claimed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE ticket_issues ADD COLUMN IF NOT EXISTS turn_id UUID REFERENCES conversation_turns(id) ON DELETE CASCADE;
ALTER TABLE proposals ADD COLUMN IF NOT EXISTS turn_id UUID REFERENCES conversation_turns(id) ON DELETE CASCADE;
ALTER TABLE issue_decisions ADD COLUMN IF NOT EXISTS turn_id UUID REFERENCES conversation_turns(id) ON DELETE CASCADE;

ALTER TABLE ticket_issues
    ADD COLUMN IF NOT EXISTS turn_revision INTEGER,
    ADD COLUMN IF NOT EXISTS issue_id TEXT;
ALTER TABLE proposals ADD COLUMN IF NOT EXISTS turn_revision INTEGER;
ALTER TABLE issue_decisions ADD COLUMN IF NOT EXISTS turn_revision INTEGER;

-- Existing tickets keep their ticket-level conflict target. Native turns own
-- independent proposal and decision rows for each draft revision.
DO $$
DECLARE
    review_table REGCLASS;
    old_constraint TEXT;
BEGIN
    FOREACH review_table IN ARRAY ARRAY['proposals'::regclass, 'issue_decisions'::regclass]
    LOOP
        FOR old_constraint IN
            SELECT conname FROM pg_constraint
            WHERE conrelid = review_table AND pg_get_constraintdef(oid) = 'UNIQUE (ticket_id, issue_id)'
        LOOP
            EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', review_table, old_constraint);
        END LOOP;
    END LOOP;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS proposals_legacy_issue_idx
    ON proposals (ticket_id, issue_id) WHERE turn_revision IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS proposals_turn_issue_idx
    ON proposals (turn_id, turn_revision, issue_id) WHERE turn_revision IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS decisions_legacy_issue_idx
    ON issue_decisions (ticket_id, issue_id) WHERE turn_revision IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS decisions_turn_issue_idx
    ON issue_decisions (turn_id, turn_revision, issue_id) WHERE turn_revision IS NOT NULL;

UPDATE tickets t SET resolved_at = confirmed.sent_at
FROM (SELECT ticket_id, max(sent_at) AS sent_at FROM outbound_log GROUP BY ticket_id) confirmed
WHERE t.id = confirmed.ticket_id AND t.status = 'resolved' AND t.resolved_at IS NULL;

ALTER TABLE safety_send_attempts
    ADD COLUMN IF NOT EXISTS id UUID NOT NULL DEFAULT gen_random_uuid(),
    ADD COLUMN IF NOT EXISTS turn_id UUID,
    ADD COLUMN IF NOT EXISTS attempt_no SMALLINT NOT NULL DEFAULT 1 CHECK (attempt_no IN (1, 2));

DO $$
DECLARE
    old_constraint TEXT;
BEGIN
    FOR old_constraint IN
        SELECT conname FROM pg_constraint
        WHERE conrelid = 'safety_send_attempts'::regclass
          AND pg_get_constraintdef(oid) IN (
              'PRIMARY KEY (ticket_id)', 'UNIQUE (tenant_id, source_scope, conversation, reply_day)'
          )
    LOOP
        EXECUTE format('ALTER TABLE safety_send_attempts DROP CONSTRAINT %I', old_constraint);
    END LOOP;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'safety_send_attempts'::regclass AND contype = 'p') THEN
        ALTER TABLE safety_send_attempts ADD PRIMARY KEY (id);
    END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS safety_send_attempts_legacy_idx
    ON safety_send_attempts (ticket_id) WHERE turn_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS safety_send_attempts_turn_idx
    ON safety_send_attempts (turn_id, attempt_no) WHERE turn_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS safety_send_attempts_conversation_idx
    ON safety_send_attempts (tenant_id, source_scope, conversation, reply_day);

-- Keep existing checkpoint and review behavior for historical tickets. The first
-- known turn uses the ticket UUID so this backfill can be reapplied safely.
INSERT INTO conversation_turns (id, ticket_id, checkpoint_thread_id, processing_lease_until, status, admission, created_at)
SELECT id, id, thread_id, intake_lease_until,
       CASE
           WHEN status IN ('resolved', 'partially_resolved') THEN 'resolved'
           WHEN status = 'send_failed' THEN 'uncertain'
           WHEN status IN ('open', 'draft_pending', 'needs_human_reply', 'failed') THEN status
           ELSE 'needs_human_reply'
       END,
       COALESCE(intake_safety, '{}'::jsonb), created_at
FROM tickets
WHERE active_turn_id IS NULL AND status NOT IN ('ignored', 'ignored_spam')
ON CONFLICT (id) DO NOTHING;

UPDATE tickets SET active_turn_id = id
WHERE active_turn_id IS NULL AND EXISTS (SELECT 1 FROM conversation_turns WHERE id = tickets.id);

UPDATE ticket_issues SET turn_id = ticket_id
WHERE turn_id IS NULL AND EXISTS (SELECT 1 FROM conversation_turns WHERE id = ticket_id);

UPDATE proposals SET turn_id = ticket_id
WHERE turn_id IS NULL AND EXISTS (SELECT 1 FROM conversation_turns WHERE id = ticket_id);

UPDATE issue_decisions SET turn_id = ticket_id
WHERE turn_id IS NULL AND EXISTS (SELECT 1 FROM conversation_turns WHERE id = ticket_id);

INSERT INTO conversation_messages (
    ticket_id, turn_id, tenant_id, direction, sender_role, sender, subject, body,
    source_scope, channel_id, provider_message_id, message_reference, sender_key, recorded_at, admission, legacy_key
)
SELECT t.id, v.id, t.tenant_id, 'inbound',
       CASE WHEN COALESCE(t.intake_safety->'reasons', '[]'::jsonb) ?|
           ARRAY['automated_reply', 'system_sender', 'out_of_office'] THEN 'system' ELSE 'customer' END,
       t.sender, t.subject, t.body, t.safety_source_scope,
       CASE WHEN t.source = 'slack' THEN t.source_meta->>'channel_id' END,
       CASE WHEN t.source = 'slack' AND t.external_id ~ '^[^:]+:[0-9]+\.[0-9]+$'
            THEN split_part(t.external_id, ':', 2) ELSE t.external_id END,
       t.safety_message_ref, t.safety_sender, t.created_at,
       COALESCE(t.intake_safety, '{}'::jsonb), 'ticket:' || t.id
FROM tickets t LEFT JOIN conversation_turns v ON v.id = t.id
WHERE NOT EXISTS (SELECT 1 FROM conversation_messages m WHERE m.ticket_id = t.id AND m.direction = 'inbound')
ON CONFLICT DO NOTHING;

-- An outbound log proves delivery. A claim alone does not. Use the stored claim
-- text only when it can be attributed to the sole delivered message.
WITH delivered AS (
    SELECT o.*, count(*) OVER (PARTITION BY o.ticket_id) AS delivery_count
    FROM outbound_log o
)
INSERT INTO conversation_messages (
    ticket_id, turn_id, tenant_id, direction, sender_role, body,
    source_scope, provider_message_id, recorded_at, legacy_key
)
SELECT t.id, v.id, t.tenant_id, 'outbound', 'system',
       CASE WHEN o.delivery_count = 1 AND c.status = 'sent' THEN c.final_message END,
       t.safety_source_scope, o.message_id, o.sent_at, 'outbound:' || o.id
FROM delivered o
JOIN tickets t ON t.id = o.ticket_id
LEFT JOIN conversation_turns v ON v.id = t.id
LEFT JOIN ticket_send_claims c ON c.ticket_id = t.id AND c.tenant_id = t.tenant_id
WHERE NOT EXISTS (
    SELECT 1 FROM conversation_messages m
    WHERE m.ticket_id = t.id AND m.direction = 'outbound' AND m.provider_message_id = o.message_id
)
ON CONFLICT DO NOTHING;

WITH unique_conversations AS (
    SELECT tenant_id, safety_source_scope, safety_conversation
    FROM tickets
    WHERE safety_source_scope IS NOT NULL AND safety_conversation IS NOT NULL
    GROUP BY tenant_id, safety_source_scope, safety_conversation HAVING count(*) = 1
)
UPDATE tickets t SET conversation_current = TRUE
FROM unique_conversations u
WHERE (t.tenant_id, t.safety_source_scope, t.safety_conversation)
    = (u.tenant_id, u.safety_source_scope, u.safety_conversation);

CREATE UNIQUE INDEX IF NOT EXISTS tickets_current_conversation_idx
    ON tickets (tenant_id, safety_source_scope, safety_conversation)
    WHERE conversation_current;

CREATE OR REPLACE VIEW active_ticket_proposals AS
SELECT p.* FROM proposals p JOIN tickets t ON t.id = p.ticket_id AND t.tenant_id = p.tenant_id
LEFT JOIN conversation_turns v ON v.id = t.active_turn_id AND v.ticket_id = t.id
WHERE (p.turn_revision IS NULL AND (t.active_turn_id IS NULL OR t.active_turn_id = t.id))
   OR (p.turn_id = v.id AND p.turn_revision = v.revision);

CREATE OR REPLACE VIEW active_ticket_issues AS
SELECT i.* FROM ticket_issues i JOIN tickets t ON t.id = i.ticket_id
LEFT JOIN conversation_turns v ON v.id = t.active_turn_id AND v.ticket_id = t.id
WHERE (i.turn_revision IS NULL AND (t.active_turn_id IS NULL OR t.active_turn_id = t.id))
   OR (i.turn_id = v.id AND i.turn_revision = v.revision);

CREATE OR REPLACE VIEW active_ticket_issue_decisions AS
SELECT d.* FROM issue_decisions d JOIN tickets t ON t.id = d.ticket_id AND t.tenant_id = d.tenant_id
LEFT JOIN conversation_turns v ON v.id = t.active_turn_id AND v.ticket_id = t.id
WHERE (d.turn_revision IS NULL AND (t.active_turn_id IS NULL OR t.active_turn_id = t.id))
   OR (d.turn_id = v.id AND d.turn_revision = v.revision);

CREATE OR REPLACE VIEW active_ticket_claims AS
SELECT c.ticket_id, c.tenant_id, c.status, c.final_message, c.final_hash, c.claimed_by, c.claimed_at
FROM ticket_send_claims c JOIN tickets t ON t.id = c.ticket_id AND t.tenant_id = c.tenant_id
WHERE t.active_turn_id IS NULL OR t.active_turn_id = t.id
UNION ALL
SELECT t.id, t.tenant_id, c.status, c.final_message, c.final_hash, NULL::text, c.claimed_at
FROM conversation_turn_claims c JOIN tickets t ON t.active_turn_id = c.turn_id;
