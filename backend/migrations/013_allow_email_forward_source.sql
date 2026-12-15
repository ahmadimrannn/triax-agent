-- Step 2D: Allow 'email_forward' in tickets.source check constraint if present

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'tickets_source_check'
    ) THEN
        ALTER TABLE tickets DROP CONSTRAINT tickets_source_check;
        ALTER TABLE tickets ADD CONSTRAINT tickets_source_check
            CHECK (source IN ('gmail', 'slack', 'webhook', 'email_forward'));
    END IF;
END $$;
