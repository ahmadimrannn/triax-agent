ALTER TABLE conversation_messages
    ADD COLUMN IF NOT EXISTS detected_language TEXT,
    ADD COLUMN IF NOT EXISTS language_confident BOOLEAN NOT NULL DEFAULT FALSE;

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'conversation_messages'::regclass
                   AND conname = 'conversation_messages_language_check') THEN
        ALTER TABLE conversation_messages ADD CONSTRAINT conversation_messages_language_check
            CHECK (detected_language IS NULL OR detected_language IN ('en', 'es', 'hi', 'ur', 'roman_ur'));
    END IF;
END $$;
