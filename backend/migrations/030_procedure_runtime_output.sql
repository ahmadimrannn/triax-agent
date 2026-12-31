-- Preserve the result of a committed step across graph retries.
ALTER TABLE procedure_runs
    ADD COLUMN last_output_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN origin_thread_id TEXT,
    ADD COLUMN last_answer_turn_id UUID,
    ADD COLUMN last_answer_revision INTEGER,
    ADD COLUMN question_queued BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN next_question_run_id UUID;

UPDATE procedure_runs SET origin_thread_id = thread_id WHERE origin_thread_id IS NULL;
ALTER TABLE procedure_runs ALTER COLUMN origin_thread_id SET NOT NULL;
