"""Review and execute one explicitly approved connector POST at most once."""

import base64
import hmac
import json
from uuid import UUID

from connectors.configuration import expand_operations
from connectors.rest import RestConnector, render_template
from connectors.runner import _APPROVED_WRITE, contains_sensitive_data
from connectors.vault import _master_key, decrypt_secret, unwrap_tenant_key
from graph.nodes.context_node import runner
from tools import db_pool


class ApprovalError(ValueError):
    """Report an unavailable or stale approval without exposing data."""


async def _snapshot(cur, tenant_id: UUID, connector_id: UUID, ticket_id: UUID, operation: str):
    await cur.execute("SELECT customer_id FROM tickets WHERE tenant_id = %s AND id = %s", (tenant_id, ticket_id))
    candidate = await cur.fetchone()
    if not candidate or not candidate["customer_id"]:
        raise ApprovalError("A verified ticket and enabled REST connector are required")
    await cur.execute("SELECT id FROM customers WHERE tenant_id = %s AND id = %s AND merged_into_id IS NULL FOR UPDATE", (tenant_id, candidate["customer_id"]))
    if not await cur.fetchone():
        raise ApprovalError("Customer identity is no longer current")
    await cur.execute("""SELECT c.config, c.allowed_fields, c.encrypted_secret, k.encrypted_key,
                         t.customer_id, t.identity_level, t.identity_source, t.active_turn_id
                  FROM connector_configs c JOIN tickets t ON t.tenant_id = c.tenant_id
                  LEFT JOIN connector_tenant_keys k ON k.tenant_id = c.tenant_id
                  WHERE c.tenant_id = %s AND c.id = %s AND c.kind = 'rest' AND c.enabled AND t.id = %s
                  FOR UPDATE OF c, t""", (tenant_id, connector_id, ticket_id))
    row = await cur.fetchone()
    if not row or row["identity_level"] != "verified" or row.get("identity_source") not in {"slack_signed"} or row["customer_id"] != candidate["customer_id"]:
        raise ApprovalError("A verified ticket and enabled REST connector are required")
    revision = None
    if row["active_turn_id"]:
        await cur.execute("SELECT revision FROM conversation_turns WHERE id = %s AND ticket_id = %s FOR UPDATE", (row["active_turn_id"], ticket_id))
        turn = await cur.fetchone()
        if not turn:
            raise ApprovalError("Ticket turn is no longer current")
        revision = turn["revision"]
    await cur.execute("SELECT type, system, value FROM customer_identifiers WHERE tenant_id = %s AND customer_id = %s", (tenant_id, row["customer_id"]))
    candidates = {}
    namespace = row["config"].get("identity_system", "")
    for item in await cur.fetchall():
        if item["type"] == "external_id" and (not namespace or item["system"] != namespace):
            continue
        candidates.setdefault(item["type"], set()).add(item["value"])
    identity = {kind: next(iter(values)) for kind, values in candidates.items() if len(values) == 1}
    options = dict(expand_operations("rest", row["config"]))
    if operation not in options:
        raise ApprovalError("Connector operation not found")
    config = options[operation]
    connector = RestConnector(config, {}, cache_namespace=f"{tenant_id}:{connector_id}")
    if connector.scope != "write" or any(not identity.get(field) for field in connector.required_identity_fields):
        raise ApprovalError("A POST operation and its verified identity fields are required")
    prefix = operation + "." if operation else ""
    fields = sorted(field[len(prefix):] for field in row["allowed_fields"] if field.startswith(prefix))
    encrypted = bytes(row["encrypted_secret"]) if row["encrypted_secret"] else b""
    material = {"tenant": str(tenant_id), "ticket": str(ticket_id), "connector": str(connector_id),
                "customer": str(row["customer_id"]), "turn": str(row["active_turn_id"] or ""), "revision": revision,
                "operation": operation, "config": config, "identity": identity, "fields": fields,
                "encrypted": base64.b64encode(encrypted).decode()}
    digest = hmac.digest(_master_key(), json.dumps(material, sort_keys=True, separators=(",", ":")).encode(), "sha256")
    return row, config, identity, fields, encrypted, digest


async def prepare_post(tenant_id: UUID, connector_id: UUID, ticket_id: UUID, operation: str) -> dict:
    """Create a short-lived preview bound to current identity and settings."""
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"connector-post:{tenant_id}",))
                await cur.execute("SELECT count(*) AS total FROM connector_post_approvals WHERE tenant_id = %s AND status = 'pending' AND expires_at > now()", (tenant_id,))
                if (await cur.fetchone())["total"] >= 100:
                    raise ApprovalError("Too many pending connector approvals")
                row, config, identity, _, encrypted, digest = await _snapshot(cur, tenant_id, connector_id, ticket_id, operation)
                endpoint = config["endpoint"]
                preview = {"url": config["base_url"].rstrip("/") + render_template(endpoint["path"], identity, url=True),
                           "body": render_template(endpoint.get("body"), identity)}
                if encrypted:
                    key = unwrap_tenant_key(tenant_id, row["encrypted_key"])
                    credentials = json.loads(decrypt_secret(tenant_id, connector_id, key, encrypted))
                    sensitive = tuple(value.encode() for value in credentials.values() if isinstance(value, str) and value) + (encrypted,)
                    if contains_sensitive_data(json.dumps(preview, ensure_ascii=False).encode(), sensitive):
                        raise ApprovalError("The request preview contains a credential")
                await cur.execute("""INSERT INTO connector_post_approvals
                    (tenant_id, connector_id, ticket_id, customer_id, operation, fingerprint)
                    VALUES (%s, %s, %s, %s, %s, %s) RETURNING id, expires_at""",
                    (tenant_id, connector_id, ticket_id, row["customer_id"], operation, digest))
                approval = await cur.fetchone()
    return {"approval_id": approval["id"], "expires_at": approval["expires_at"], "method": "POST",
            **preview,
            "warning": "This request can change the external system. Approval permits one attempt."}


async def execute_approved_post(tenant_id: UUID, approval_id: UUID, admin_id: UUID) -> dict:
    """Claim one reviewed request before executing it without retries."""
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("""SELECT *, expires_at > clock_timestamp() AS valid FROM connector_post_approvals
                    WHERE tenant_id = %s AND id = %s FOR UPDATE""", (tenant_id, approval_id))
                approval = await cur.fetchone()
                if not approval or approval["status"] != "pending" or not approval["valid"]:
                    raise ApprovalError("Approval is expired or already used")
                row, config, identity, fields, encrypted, digest = await _snapshot(
                    cur, tenant_id, approval["connector_id"], approval["ticket_id"], approval["operation"])
                if not hmac.compare_digest(bytes(approval["fingerprint"]), digest):
                    raise ApprovalError("Ticket, identity, credentials, or connector settings changed")
                credentials = {}
                if encrypted:
                    key = unwrap_tenant_key(tenant_id, row["encrypted_key"])
                    credentials = json.loads(decrypt_secret(tenant_id, approval["connector_id"], key, encrypted))
                connector = RestConnector(config, credentials, cache_namespace=f"{tenant_id}:{approval['connector_id']}")
                await cur.execute("""UPDATE connector_post_approvals SET status = 'claimed', claimed_at = now(), claimed_by = %s
                    WHERE tenant_id = %s AND id = %s AND status = 'pending' AND expires_at > clock_timestamp() RETURNING id""", (str(admin_id), tenant_id, approval_id))
                if not await cur.fetchone():
                    raise ApprovalError("Approval was already used")
    status, data, reason = "uncertain", {}, "connector_post_outcome_uncertain"
    try:
        sensitive = tuple(value.encode() for value in credentials.values() if isinstance(value, str) and value)
        if encrypted:
            sensitive += (encrypted,)
        result = await runner.run(connector, {"tenant_id": tenant_id, "ticket_id": approval["ticket_id"],
            "customer_id": approval["customer_id"], "identity_level": "verified"}, approval["connector_id"],
            identity, set(fields), max_bytes=connector.max_bytes, sensitive_values=sensitive, _write_approval=_APPROVED_WRITE)
        if result.status == "success":
            status, data, reason = "succeeded", result.data, None
    except Exception:
        pass
    finally:
        try:
            await db_pool.execute("UPDATE connector_post_approvals SET status = %s WHERE tenant_id = %s AND id = %s AND status = 'claimed'",
                                  (status, tenant_id, approval_id))
        except Exception:
            status, data, reason = "uncertain", {}, "connector_post_outcome_uncertain"
    return {"status": status, "data": data, "hold_reason": reason}
