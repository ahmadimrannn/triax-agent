-- Step 1C & 1F: Shadow mode tracking and reviewer edit history on proposals

ALTER TABLE proposals
    ADD COLUMN IF NOT EXISTS would_auto_send BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS shadow_verdict TEXT CHECK (shadow_verdict IN ('correct', 'wrong')),
    ADD COLUMN IF NOT EXISTS shadow_note TEXT,
    ADD COLUMN IF NOT EXISTS original_draft_text TEXT,
    ADD COLUMN IF NOT EXISTS was_edited BOOLEAN NOT NULL DEFAULT FALSE;
