-- Permit metadata edits only through the guarded draft authoring endpoint.
DO $$
DECLARE fk_name text;
BEGIN
    SELECT conname INTO fk_name FROM pg_constraint
    WHERE conrelid = 'procedure_versions'::regclass AND contype = 'f'
      AND confrelid = 'procedures'::regclass
      AND array_length(conkey, 1) = 3;
    IF fk_name IS NULL THEN
        RAISE EXCEPTION 'Procedure metadata foreign key not found';
    END IF;
    EXECUTE format('ALTER TABLE procedure_versions DROP CONSTRAINT %I', fk_name);
END $$;
ALTER TABLE procedure_versions ADD CONSTRAINT procedure_versions_metadata_fk
    FOREIGN KEY (tenant_id, procedure_id, trigger_intent)
    REFERENCES procedures (tenant_id, id, trigger_intent) ON UPDATE CASCADE;
