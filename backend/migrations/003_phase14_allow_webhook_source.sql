-- Phase 14: Allow 'webhook' (and any registered adapter source) in tickets.source

ALTER TABLE tickets
    DROP CONSTRAINT IF EXISTS tickets_source_check;

ALTER TABLE tickets
    ADD CONSTRAINT tickets_source_check
    CHECK (source IS NULL OR length(trim(source)) > 0);
