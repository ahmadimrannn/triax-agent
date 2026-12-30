"""Schema ownership inventory; this does not implement workspace deletion."""

TENANT_TABLES = frozenset({
    "approved_qa", "connector_call_audit", "connector_configs",
    "connector_post_approvals", "connector_runtime_state", "connector_tenant_keys",
    "conversation_messages", "crm_vip_cache", "crm_writebacks", "customer_identifiers",
    "customer_merges", "customers", "dead_letter_jobs", "document_chunks", "documents",
    "eval_runs", "inbound_events", "inbound_safety_buckets", "integration_resources",
    "integrations", "issue_decisions", "jobs", "oauth_states", "proposals",
    "safety_send_attempts", "slack_review_messages", "tenant_admins", "tenant_templates",
    "ticket_send_claims", "tickets", "token_usage_log", "tracking_cache",
})

# These tables do not carry a tenant_id and require verified ownership traversal.
OWNED_TABLES = {
    "tenants": "id",
    "outbound_log": "ticket_id",
    "ticket_issues": "ticket_id",
    "conversation_turns": "ticket_id",
    "conversation_turn_claims": "turn_id",
    "checkpoints": "thread_id",
    "checkpoint_blobs": "thread_id",
    "checkpoint_writes": "thread_id",
}

# Global framework state has no tenant message content.
GLOBAL_TABLES = {
    "checkpoint_migrations": "LangGraph checkpoint schema version",
    "proxy_nonces": "short-lived replay-prevention nonces",
    "tenant_deletion_log": "content-free audit record deliberately retained after tenant deletion",
}
