"""Read one verified customer's data through the existing connector runner."""

import json
from typing import Any

from connectors.configuration import expand_operations
from connectors.rest import RestConnector
from connectors.sql import SqlConnector
from connectors.vault import decrypt_secret, unwrap_tenant_key
from graph.nodes.context_node import runner
from tools import db_pool


class ProcedureReadError(Exception):
    """The selected read could not be completed safely."""


async def read_catalog(tenant_id: Any) -> dict[str, set[str]]:
    """Return enabled read operations, never REST POST operations."""
    rows = await db_pool.fetch_all(
        """SELECT name, kind, config FROM connector_configs
           WHERE tenant_id = %s AND enabled AND kind IN ('rest', 'sql')""", (tenant_id,),
    )
    catalog = {"identity": {"verify"}}
    for row in rows:
        try:
            operations = expand_operations(row["kind"], row["config"])
        except (KeyError, TypeError, ValueError):
            continue
        for name, config in operations:
            if row["kind"] == "rest" and str(config.get("endpoint", {}).get("method", "GET")).upper() != "GET":
                continue
            catalog.setdefault(row["name"], set()).add(name or "default")
    return catalog


async def verified_identity(state: dict) -> dict[str, str]:
    """Load identity from the active ticket, not from a procedure variable."""
    tenant_id, ticket_id = state.get("tenant_id"), state.get("ticket_id")
    if not tenant_id or not ticket_id or state.get("identity_level") != "verified":
        raise ProcedureReadError("Verified identity is required")
    ticket = await db_pool.fetch_one(
        """SELECT t.customer_id, t.identity_level, t.identity_source, t.source, t.active_turn_id,
                  v.revision AS active_revision
           FROM tickets t LEFT JOIN conversation_turns v
             ON v.id = t.active_turn_id AND v.ticket_id = t.id
           WHERE t.tenant_id = %s AND t.id = %s""", (tenant_id, ticket_id),
    )
    if (not ticket or ticket["identity_level"] != "verified" or ticket["identity_source"] != "slack_signed"
            or ticket["source"] != "slack" or state.get("source") != "slack"
            or state.get("identity_source") != ticket["identity_source"]
            or not ticket["customer_id"] or str(ticket["customer_id"]) != str(state.get("customer_id"))):
        raise ProcedureReadError("Verified identity is required")
    if ticket["active_turn_id"] and (not state.get("turn_id")
                                      or str(ticket["active_turn_id"]) != str(state["turn_id"])
                                      or ticket["active_revision"] != state.get("turn_revision")):
        raise ProcedureReadError("The ticket turn is no longer current")
    identifiers = await db_pool.fetch_all(
        """SELECT type, system, value FROM customer_identifiers
           WHERE tenant_id = %s AND customer_id = %s""", (tenant_id, ticket["customer_id"]),
    )
    candidates: dict[str, set[str]] = {}
    for item in identifiers:
        if item["type"] != "external_id":
            candidates.setdefault(item["type"], set()).add(item["value"])
    return {key: next(iter(values)) for key, values in candidates.items() if len(values) == 1}


async def read_operation(state: dict, connector_name: str, operation: str,
                         inputs: dict[str, Any]) -> dict | None:
    """Execute exactly one configured read operation for the verified customer."""
    identity = await verified_identity(state)
    if connector_name == "identity" and operation == "verify":
        return {"verified": True, "email": identity.get("email")}
    tenant_id = state["tenant_id"]
    row = await db_pool.fetch_one(
        """SELECT c.id, c.kind, c.config, c.encrypted_secret, c.allowed_fields, k.encrypted_key
           FROM connector_configs c LEFT JOIN connector_tenant_keys k ON k.tenant_id = c.tenant_id
           WHERE c.tenant_id = %s AND c.name = %s AND c.enabled AND c.kind IN ('rest', 'sql')""",
        (tenant_id, connector_name),
    )
    if not row:
        raise ProcedureReadError("Read connector is unavailable")
    try:
        operations = dict(expand_operations(row["kind"], row["config"]))
        name = "" if operation == "default" else operation
        config = operations[name]
        if row["kind"] == "rest" and str(config.get("endpoint", {}).get("method", "GET")).upper() != "GET":
            raise ProcedureReadError("Write operations are not permitted")
        if any(key not in identity or str(value).casefold() != identity[key].casefold()
               for key, value in inputs.items()):
            raise ProcedureReadError("Input does not match verified identity")
        credentials = {}
        if row["encrypted_secret"]:
            key = unwrap_tenant_key(tenant_id, row["encrypted_key"])
            credentials = json.loads(decrypt_secret(tenant_id, row["id"], key, row["encrypted_secret"]))
        connector = (RestConnector(config, credentials, cache_namespace=f"{tenant_id}:{row['id']}")
                     if row["kind"] == "rest" else SqlConnector(config, credentials))
        if connector.scope != "read":
            raise ProcedureReadError("Write operations are not permitted")
        # The procedure executor owns the three-attempt retry budget.
        connector.max_attempts = 1
        prefix = name + "." if name else ""
        fields = {field[len(prefix):] for field in row["allowed_fields"] if field.startswith(prefix)}
        sensitive = tuple(value.encode() for value in credentials.values() if isinstance(value, str) and value)
        result = await runner.run(connector, state, row["id"], identity, fields,
                                  max_bytes=connector.max_bytes, sensitive_values=sensitive)
        if result.status != "success":
            raise ProcedureReadError("Connector read failed")
        if await verified_identity(state) != identity:
            raise ProcedureReadError("Verified identity changed during connector read")
        return result.data or None
    except ProcedureReadError:
        raise
    except Exception as exc:
        raise ProcedureReadError("Connector read failed") from exc
