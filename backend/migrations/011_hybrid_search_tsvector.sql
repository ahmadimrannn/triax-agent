-- Step 1B: Hybrid search tsvector column and GIN index on document_chunks

ALTER TABLE document_chunks
    ADD COLUMN IF NOT EXISTS search_tsv tsvector
    GENERATED ALWAYS AS (to_tsvector('english', coalesce(chunk_text, ''))) STORED;

CREATE INDEX IF NOT EXISTS idx_document_chunks_search_tsv
    ON document_chunks USING GIN (search_tsv);
