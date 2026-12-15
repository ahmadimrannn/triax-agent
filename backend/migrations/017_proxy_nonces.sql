CREATE TABLE IF NOT EXISTS proxy_nonces (
    nonce TEXT PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_proxy_nonces_created_at ON proxy_nonces (created_at);
