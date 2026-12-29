"""Load verified customer data through the shared connector runner."""

import json

from connectors.audit import begin_connector_audit, write_connector_audit
from connectors.configuration import expand_operations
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
               WHERE c.tenant_id = %s AND c.enabled AND c.kind IN ('rest', 'sql') ORDER BY c.id""", (tenant_id,),
        )
        if not configs:
            return {"connector_context": {}, "connector_holds": []}
        ticket = await db_pool.fetch_one(
            """SELECT t.customer_id, t.identity_level, t.identity_source, t.active_turn_id, v.revision AS active_revision
               FROM tickets t LEFT JOIN conversation_turns v ON v.id = t.active_turn_id AND v.ticket_id = t.id
               WHERE t.tenant_id = %s AND t.id = %s""",
            (tenant_id, ticket_id),
        )
        current_turn = not state.get("turn_id") or (ticket and str(ticket["active_turn_id"]) == str(state["turn_id"]) and ticket["active_revision"] == state.get("turn_revision"))
        verified = bool(ticket and ticket["identity_level"] == "verified" and ticket.get("identity_source") in {"slack_signed"} and
                        ticket["customer_id"] and str(ticket["customer_id"]) == str(state.get("customer_id")) and
                        state.get("identity_level") == "verified" and current_turn)
        identity = {}
        if verified:
            identifiers = await db_pool.fetch_all(
                """SELECT type, system, value FROM customer_identifiers
                   WHERE tenant_id = %s AND customer_id = %s ORDER BY type, value""",
                (tenant_id, ticket["customer_id"]),
            )
            candidates = {}
            external_ids = {}
            for item in identifiers:
                if item["type"] == "external_id":
                    external_ids.setdefault(item["system"], set()).add(item["value"])
                    continue
                candidates.setdefault(item["type"], set()).add(item["value"])
            identity = {kind: next(iter(values)) for kind, values in candidates.items() if len(values) == 1}
        output, holds = {}, []
        mapping = (state.get("tenant_config") or {}).get("intent_connector_map", {"order_status": ["shopify", "shipping", "stripe"], "billing": ["stripe"]})
        categories = {str(issue.get("category") or "") for issue in state.get("issues", [])}
        from connectors.commerce_rules import classify_order_status_request
        if classify_order_status_request(state.get("message_body") or state.get("ticket_text") or ""):
            categories.add("order_status")
        mapped_ids = {str(name) for category in categories for name in mapping.get(category, [])}
        for config in configs:
            selected = state.get("connector_ids")
            allowed = {str(item) for item in selected} if selected is not None else mapped_ids
            if str(config["id"]) not in allowed:
                continue
            if not verified:
                reason = "connector_skipped_unverified_identity"
                await write_connector_audit({"tenant_id": tenant_id, "ticket_id": ticket_id,
                    "connector_id": config["id"], "status": "skipped", "latency_ms": 0,
                    "response_bytes": 0, "hold_reason": reason, "error_code": None})
                holds.append(reason)
                continue
            try:
                connector_identity = dict(identity)
                namespace = config["config"].get("identity_system", "")
                external = external_ids.get(namespace, set()) if verified and namespace else set()
                if len(external) == 1:
                    connector_identity["external_id"] = next(iter(external))
                credentials = {}
                if config["encrypted_secret"]:
                    key = unwrap_tenant_key(tenant_id, config["encrypted_key"])
                    credentials = json.loads(decrypt_secret(tenant_id, config["id"], key, config["encrypted_secret"]))
                connector_type = get_connector(config["kind"])
                helper = state.get("connector_schema_helper")
                if helper and config["kind"] == "sql":
                    operations = [("", SqlSchemaConnector(config["config"], credentials, helper["schema"], helper["table"]))]
                else:
                    operations = [(name, connector_type(settings, credentials, cache_namespace=f"{tenant_id}:{config['id']}") if config["kind"] == "rest" else connector_type(settings, credentials)) for name, settings in expand_operations(config["kind"], config["config"])]
            except Exception:
                await write_connector_audit({"tenant_id": tenant_id, "ticket_id": ticket_id,
                    "connector_id": config["id"], "status": "failed", "latency_ms": 0,
                    "response_bytes": 0, "hold_reason": "connector_unavailable", "error_code": "invalid_connector_configuration"})
                holds.append("connector_unavailable")
                continue
            sensitive = tuple(value.encode() for value in credentials.values() if isinstance(value, str) and value)
            if config["encrypted_secret"]:
                sensitive += (bytes(config["encrypted_secret"]),)
            for operation, connector in operations:
                if connector.scope == "write":
                    reason = "connector_post_requires_approval"
                    await write_connector_audit({"tenant_id": tenant_id, "ticket_id": ticket_id,
                        "connector_id": config["id"], "status": "skipped", "latency_ms": 0,
                        "response_bytes": 0, "hold_reason": reason, "error_code": None})
                    holds.append(reason)
                    continue
                if state.get("connector_schema_helper"):
                    fields = {"rows.column_name", "rows.data_type"}
                elif operation:
                    prefix = operation + "."
                    fields = {field[len(prefix):] for field in config["allowed_fields"] if field.startswith(prefix)}
                else:
                    fields = set(config["allowed_fields"])
                result = await runner.run(connector, state, config["id"], connector_identity, fields,
                                          max_bytes=connector.max_bytes, sensitive_values=sensitive)
                if result.hold_reason:
                    holds.append(result.hold_reason)
                if result.data:
                    if operation:
                        output.setdefault(str(config["id"]), {})[operation] = result.data
                    else:
                        output[str(config["id"])] = result.data
        from utils.redaction import redact
        return {"connector_context": redact(output), "connector_holds": list(dict.fromkeys(holds))}
    except Exception:
        # A failed audit or configuration lookup must never permit an automatic reply.
        return {"connector_context": {}, "connector_holds": ["connector_unavailable"]}
