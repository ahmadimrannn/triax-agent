"""Load verified customer data through the shared connector runner."""

import json

from connectors.audit import begin_connector_audit, write_connector_audit
from connectors.rest import RestConnector
from connectors.registry import CONNECTORS, get_connector, register_connector
from connectors.runner import ConnectorRunner
from connectors.runtime_state import DatabaseRuntimeState
from connectors.sql import SqlConnector, SqlSchemaConnector
from connectors.vault import decrypt_secret, unwrap_tenant_key
from tools import db_pool

runner = ConnectorRunner(write_connector_audit, runtime_state=DatabaseRuntimeState(), begin_audit=begin_connector_audit)
for connector_class in (RestConnector, SqlConnector):
    if connector_class.name not in CONNECTORS:
        register_connector(connector_class)


async def context_node(state: dict) -> dict:
    """Call enabled tenant connectors only for the resolved ticket identity."""
    tenant_id, ticket_id = state.get("tenant_id"), state.get("ticket_id")
    if not tenant_id or not ticket_id:
        return {"connector_context": {}, "connector_holds": []}
    try:
        configs = await db_pool.fetch_all(
            """SELECT c.id, c.kind, c.config, c.encrypted_secret, c.allowed_fields, k.encrypted_key
               FROM connector_configs c LEFT JOIN connector_tenant_keys k ON k.tenant_id = c.tenant_id
               WHERE c.tenant_id = %s AND c.enabled ORDER BY c.id""", (tenant_id,),
        )
        if not configs:
            return {"connector_context": {}, "connector_holds": []}
        ticket = await db_pool.fetch_one(
            """SELECT t.customer_id, t.identity_level, t.active_turn_id, v.revision AS active_revision
               FROM tickets t LEFT JOIN conversation_turns v ON v.id = t.active_turn_id AND v.ticket_id = t.id
               WHERE t.tenant_id = %s AND t.id = %s""",
            (tenant_id, ticket_id),
        )
        current_turn = not state.get("turn_id") or (ticket and str(ticket["active_turn_id"]) == str(state["turn_id"]) and ticket["active_revision"] == state.get("turn_revision"))
        verified = bool(ticket and ticket["identity_level"] == "verified" and
                        ticket["customer_id"] and str(ticket["customer_id"]) == str(state.get("customer_id")) and
                        state.get("identity_level") == "verified" and current_turn)
        identity = {}
        if verified:
            identifiers = await db_pool.fetch_all(
                """SELECT type, value FROM customer_identifiers
                   WHERE tenant_id = %s AND customer_id = %s ORDER BY type, value""",
                (tenant_id, ticket["customer_id"]),
            )
            candidates = {}
            for item in identifiers:
                if item["type"] == "external_id":
                    # External IDs need a configured provider namespace before they are safe to use.
                    continue
                candidates.setdefault(item["type"], set()).add(item["value"])
            identity = {kind: next(iter(values)) for kind, values in candidates.items() if len(values) == 1}
        output, holds = {}, []
        for config in configs:
            selected = state.get("connector_ids")
            if selected is not None and str(config["id"]) not in {str(item) for item in selected}:
                continue
            if not verified:
                reason = "connector_skipped_unverified_identity"
                await write_connector_audit({"tenant_id": tenant_id, "ticket_id": ticket_id,
                    "connector_id": config["id"], "status": "skipped", "latency_ms": 0,
                    "response_bytes": 0, "hold_reason": reason, "error_code": None})
                holds.append(reason)
                continue
            try:
                credentials = {}
                if config["encrypted_secret"]:
                    key = unwrap_tenant_key(tenant_id, config["encrypted_key"])
                    credentials = json.loads(decrypt_secret(tenant_id, config["id"], key, config["encrypted_secret"]))
                connector_type = get_connector(config["kind"])
                helper = state.get("connector_schema_helper")
                if helper and config["kind"] == "sql":
                    connector = SqlSchemaConnector(config["config"], credentials, helper["schema"], helper["table"])
                else:
                    connector = connector_type(config["config"], credentials)
            except Exception:
                await write_connector_audit({"tenant_id": tenant_id, "ticket_id": ticket_id,
                    "connector_id": config["id"], "status": "failed", "latency_ms": 0,
                    "response_bytes": 0, "hold_reason": "connector_unavailable", "error_code": "invalid_connector_configuration"})
                holds.append("connector_unavailable")
                continue
            fields = {"rows.column_name", "rows.data_type"} if state.get("connector_schema_helper") else set(config["allowed_fields"])
            sensitive = tuple(value.encode() for value in credentials.values() if isinstance(value, str) and value)
            if config["encrypted_secret"]:
                sensitive += (bytes(config["encrypted_secret"]),)
            result = await runner.run(connector, state, config["id"], identity, fields, sensitive_values=sensitive)
            if result.hold_reason:
                holds.append(result.hold_reason)
            if result.data:
                output[str(config["id"])] = result.data
        return {"connector_context": output, "connector_holds": list(dict.fromkeys(holds))}
    except Exception:
        # A failed audit or configuration lookup must never permit an automatic reply.
        return {"connector_context": {}, "connector_holds": ["connector_unavailable"]}
