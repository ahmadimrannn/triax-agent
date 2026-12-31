"""Manage tenant connector settings without returning credentials."""

import json
import importlib
import os
import re
from uuid import UUID, uuid4
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from connectors.rest import RestConnector
from connectors.action_executor import ApprovalError, execute_approved_post, prepare_post
from connectors.configuration import expand_operations
from connectors.sql import SqlConnector
from connectors.vault_store import rotate_tenant_secrets, set_secret
from connectors.vault_store import set_write_secret
from graph.nodes.context_node import context_node
from tools import db_pool
from utils.auth import AuthenticatedAdmin, get_current_admin

router = APIRouter(prefix="/dashboard/connectors")


class ConnectorSettings(BaseModel):
    """Describe non-secret connector settings."""

    name: str = Field(min_length=1, max_length=100)
    kind: str
    config: dict = Field(repr=False)
    allowed_fields: list[str] = Field(default_factory=list)
    enabled: bool = False


class WriteCredential(BaseModel):
    credential: str = Field(min_length=1, max_length=16384, repr=False)
    stripe_refunds_only_confirmed: bool = False
    stripe_invoices_only_confirmed: bool = False
    scope: Literal["default", "invoice"] = "default"


class WriteScope(BaseModel):
    enabled: bool
    scope: Literal["default", "invoice"] = "default"


class ActionPolicySettings(BaseModel):
    enabled: bool = False
    reviewer_cap_cents: int = Field(default=0, ge=0, le=9223372036854775807)
    max_per_customer_per_day: int = Field(default=0, ge=0, le=10000)


@router.put("/{connector_id}/write-credential")
async def configure_write_credential(connector_id: UUID, body: WriteCredential,
                                     admin: AuthenticatedAdmin = Depends(get_current_admin)):
    _admin(admin)
    try:
        connector = await db_pool.fetch_one("SELECT kind FROM connector_configs WHERE tenant_id = %s AND id = %s",
                                            (admin.tenant_id, connector_id))
        if (connector and connector["kind"] == "stripe" and body.scope == "default"
                and not body.stripe_refunds_only_confirmed):
            raise ValueError("Confirm that the Stripe restricted key grants refunds write only")
        if (connector and connector["kind"] == "stripe" and body.scope == "invoice"
                and not body.stripe_invoices_only_confirmed):
            raise ValueError("Confirm that the Stripe restricted key grants invoice write only")
        await set_write_secret(admin.tenant_id, connector_id, body.credential.encode("utf-8"), scope=body.scope)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Write connector not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"configured": True, "write_enabled": False}


@router.put("/{connector_id}/write-scope")
async def configure_write_scope(connector_id: UUID, body: WriteScope,
                                admin: AuthenticatedAdmin = Depends(get_current_admin)):
    _admin(admin)
    query = ("""UPDATE connector_configs SET invoice_write_enabled = %s WHERE tenant_id = %s AND id = %s
               AND kind = 'stripe' AND (NOT %s OR invoice_write_secret IS NOT NULL)
               RETURNING invoice_write_enabled AS write_enabled""" if body.scope == "invoice" else
             """UPDATE connector_configs SET write_enabled = %s WHERE tenant_id = %s AND id = %s
               AND kind IN ('stripe', 'shopify') AND (NOT %s OR write_secret IS NOT NULL)
               RETURNING write_enabled""")
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"action-switch:{admin.tenant_id}",))
        await cur.execute(query, (body.enabled, admin.tenant_id, connector_id, body.enabled))
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=409, detail="A supported connector and write credential are required")
    return row


@router.put("/action-policies/{action_type}")
async def configure_action_policy(action_type: str, body: ActionPolicySettings,
                                  admin: AuthenticatedAdmin = Depends(get_current_admin)):
    from actions.registry import REGISTRY
    _admin(admin)
    if action_type not in REGISTRY:
        raise HTTPException(status_code=404, detail="Action type not found")
    try:
        ceiling = int(os.getenv("TRIAX_ACTION_HARD_CEILING_CENTS", "0"))
        if ceiling < 0 or body.reviewer_cap_cents > ceiling:
            raise ValueError
    except ValueError:
        raise HTTPException(status_code=400, detail="Reviewer cap exceeds the configured hard ceiling") from None
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"action-switch:{admin.tenant_id}",))
        await cur.execute(
            """INSERT INTO action_policies (tenant_id, action_type, enabled, reviewer_cap_cents, max_per_customer_per_day)
           VALUES (%s,%s,%s,%s,%s) ON CONFLICT (tenant_id, action_type) DO UPDATE SET
           enabled = EXCLUDED.enabled, reviewer_cap_cents = EXCLUDED.reviewer_cap_cents,
           max_per_customer_per_day = EXCLUDED.max_per_customer_per_day
           RETURNING action_type, enabled, reviewer_cap_cents, max_per_customer_per_day""",
            (admin.tenant_id, action_type, body.enabled, body.reviewer_cap_cents, body.max_per_customer_per_day),
        )
        row = await cur.fetchone()
    return row


def _admin(admin: AuthenticatedAdmin) -> None:
    if admin.role not in {"admin", "owner"}:
        raise HTTPException(status_code=403, detail="Tenant admin required")


async def _settings(request: Request) -> ConnectorSettings:
    """Parse settings without echoing invalid request values."""
    try:
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 65536:
                raise ValueError("Settings too large")
        body = ConnectorSettings.model_validate_json(raw)
        _validate(body)
        return body
    except MysqlDriverUnavailable:
        raise HTTPException(status_code=400, detail="MySQL connector requires aiomysql in the backend environment") from None
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid connector configuration") from None


class MysqlDriverUnavailable(ValueError):
    """MySQL cannot be enabled without its backend driver."""


def _validate(body: ConnectorSettings) -> None:
    if body.enabled and body.kind == "sql" and body.config.get("dialect") == "mysql":
        try:
            importlib.import_module("aiomysql")
        except ImportError:
            raise MysqlDriverUnavailable("MySQL connector requires aiomysql in the backend environment") from None
    def reject_secret_fields(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key.lower() in {"secret", "password", "access_token", "refresh_token", "api_key", "client_secret", "authorization"}:
                    raise ValueError("Credentials must use the secret field")
                reject_secret_fields(item)
        elif isinstance(value, list):
            for item in value:
                reject_secret_fields(item)
    reject_secret_fields(body.config)
    if body.kind == "rest":
        if set(body.config) - {"base_url", "endpoint", "mapping", "endpoints", "auth", "identity_system", "max_bytes", "cache_seconds"}:
            raise ValueError("Unknown REST configuration")
        if set(body.config.get("auth", {})) - {"type", "header", "token_url"}:
            raise ValueError("Credentials must use the secret field")
        connector_type = RestConnector
    elif body.kind == "sql":
        if set(body.config) - {"dialect", "host", "port", "database", "row_limit", "timeout_seconds", "max_bytes", "allowed_tables", "query", "queries", "tls", "field_types", "identity_system", "identity_bindings", "cache_seconds"}:
            raise ValueError("Unknown SQL configuration")
        connector_type = SqlConnector
    elif body.kind in {"shopify", "stripe", "hubspot", "ship24"}:
        permitted = {"shopify": {"shop", "request_full_history"}, "stripe": set(),
                     "hubspot": {"property_mapping", "vip_rules"}, "ship24": set()}[body.kind]
        if set(body.config) - permitted or body.allowed_fields:
            raise ValueError("Invalid provider settings")
        if body.kind == "shopify":
            from connectors.commerce_clients import validate_shop_domain
            body.config["shop"] = validate_shop_domain(body.config.get("shop", ""))
        if body.kind == "hubspot":
            mapping = body.config.get("property_mapping", {})
            if not isinstance(mapping, dict) or set(mapping) - {"plan", "vip"} or any(not isinstance(v, str) or not re.fullmatch(r"[a-zA-Z0-9_]{1,100}", v) for v in mapping.values()):
                raise ValueError("Invalid property mapping")
            rules = body.config.get("vip_rules", {})
            if not isinstance(rules, dict) or set(rules) - {"vip_property", "plans", "closed_won_threshold", "currency"}:
                raise ValueError("Invalid VIP rules")
            if "vip_property" in rules and rules["vip_property"] is not True:
                raise ValueError("Invalid VIP property rule")
            plans = rules.get("plans", [])
            if not isinstance(plans, list) or len(plans) > 50 or any(not isinstance(v, str) or not 1 <= len(v) <= 100 for v in plans):
                raise ValueError("Invalid VIP plans")
            if "closed_won_threshold" in rules:
                from decimal import Decimal, InvalidOperation
                try:
                    threshold = Decimal(str(rules["closed_won_threshold"]))
                    if not threshold.is_finite() or threshold < 0:
                        raise ValueError("Invalid threshold")
                except (InvalidOperation, ValueError):
                    raise ValueError("Invalid threshold") from None
            if "currency" in rules and not re.fullmatch(r"[A-Z]{3}", str(rules["currency"])):
                raise ValueError("Invalid VIP currency")
        return
    else:
        raise ValueError("Unknown connector kind")
    namespace = body.config.get("identity_system", "")
    if namespace and (not isinstance(namespace, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,99}", namespace)):
        raise ValueError("Invalid identity system")
    available_fields = set()
    for operation, config in expand_operations(body.kind, body.config):
        if body.kind == "rest" and set(config.get("endpoint", {})) - {"method", "path", "body"}:
            raise ValueError("Unknown endpoint setting")
        connector = connector_type(config, {})
        if "external_id" in connector.required_identity_fields and not namespace:
            raise ValueError("External ID requires an identity system")
        prefix = f"{operation}." if operation else ""
        if body.kind == "rest":
            available_fields.update(prefix + field for field in connector.output_schema.model_fields)
        else:
            available_fields.update(prefix + "rows." + field for field in config.get("field_types", {}))
    if any(field not in available_fields for field in body.allowed_fields):
        raise ValueError("Unknown allowed field")


@router.get("")
async def list_connectors(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """List tenant settings and health without encrypted or plaintext secrets."""
    _admin(admin)
    rows = await db_pool.fetch_all(
        """SELECT c.id, c.name, c.kind, c.config, c.allowed_fields, c.enabled, c.health, c.health_checked_at, c.has_full_history,
                  count(a.id) AS calls,
                  count(a.id) FILTER (WHERE a.status = 'success') AS successes,
                  percentile_cont(0.95) WITHIN GROUP (ORDER BY a.latency_ms) AS p95_ms,
                  max(a.created_at) AS last_call,
                  CASE WHEN r.open_until IS NULL THEN 'closed'
                       WHEN r.open_until > now() THEN 'open' ELSE 'half_open' END AS circuit_state,
                  (SELECT x.error_code FROM connector_call_audit x WHERE x.tenant_id = c.tenant_id
                   AND x.connector_id = c.id AND x.error_code IS NOT NULL ORDER BY x.created_at DESC LIMIT 1) AS last_error
           FROM connector_configs c LEFT JOIN connector_call_audit a ON a.tenant_id = c.tenant_id AND a.connector_id = c.id
           LEFT JOIN connector_runtime_state r ON r.tenant_id = c.tenant_id AND r.connector_id = c.id
           WHERE c.tenant_id = %s GROUP BY c.id, r.open_until ORDER BY c.name""", (admin.tenant_id,),
    )
    threshold = float(os.getenv("TRIAX_CONNECTOR_HEALTH_THRESHOLD", "0.95"))
    for row in rows:
        row["healthy"] = (row["health"] == "healthy") if row["kind"] in {"shopify", "stripe", "hubspot", "ship24"} else bool(row["calls"] and row["successes"] / row["calls"] > threshold and row["circuit_state"] == "closed")
    return {"connectors": rows, "outbound_ip": os.getenv("TRIAX_OUTBOUND_IP") or None}


@router.post("", status_code=201)
async def create_connector(request: Request, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Create a connector with a default-deny field list."""
    _admin(admin)
    body = await _settings(request)
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"action-switch:{admin.tenant_id}",))
        await cur.execute(
            """INSERT INTO connector_configs (tenant_id, name, kind, config, allowed_fields, enabled)
           VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
            (admin.tenant_id, body.name, body.kind, Jsonb(body.config), body.allowed_fields, body.enabled),
        )
        row = await cur.fetchone()
    return {"id": row["id"]}


@router.put("/{connector_id}")
async def update_connector(connector_id: UUID, request: Request, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Update settings within the current tenant."""
    _admin(admin)
    body = await _settings(request)
    async with db_pool.get_db_connection() as conn, conn.transaction(), conn.cursor() as cur:
        await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"action-switch:{admin.tenant_id}",))
        await cur.execute(
            """UPDATE connector_configs SET name = %s, kind = %s, config = %s, allowed_fields = %s, enabled = %s,
                  health_generation = health_generation + 1
           WHERE tenant_id = %s AND id = %s AND kind = %s
             AND (kind <> 'shopify' OR encrypted_secret IS NULL OR config->>'shop' = %s) RETURNING id""",
            (body.name, body.kind, Jsonb(body.config), body.allowed_fields, body.enabled, admin.tenant_id, connector_id,
             body.kind, body.config.get("shop", "")),
        )
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Connector not found")
    if body.enabled and body.kind == "stripe":
        from tools.database.jobs import enqueue_job
        await enqueue_job(admin.tenant_id, "connector_health", f"connector-health:{connector_id}:{uuid4()}", {"connector_id": str(connector_id)})
    return {"id": row["id"]}


@router.put("/{connector_id}/credentials")
async def save_credentials(connector_id: UUID, request: Request, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Store credentials and never return them."""
    _admin(admin)
    try:
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 16384:
                raise ValueError("Credentials are too large")
        payload = json.loads(raw)
        credentials = payload.get("credentials")
        if not isinstance(credentials, dict) or not all(isinstance(key, str) and isinstance(value, str) for key, value in credentials.items()):
            raise ValueError("Invalid credentials")
        connector = await db_pool.fetch_one("SELECT kind FROM connector_configs WHERE tenant_id = %s AND id = %s", (admin.tenant_id, connector_id))
        if not connector:
            raise LookupError("Connector not found")
        if connector["kind"] == "stripe" and (set(credentials) != {"restricted_key"} or not credentials["restricted_key"].startswith("rk_")):
            raise ValueError("A restricted Stripe key is required")
        if connector["kind"] in {"shopify", "hubspot"}:
            raise ValueError("OAuth credentials cannot be pasted")
        if connector["kind"] == "ship24" and (set(credentials) != {"api_key"} or not credentials["api_key"]):
            raise ValueError("A tracking API key is required")
        await set_secret(admin.tenant_id, connector_id, json.dumps(credentials).encode())
        if connector["kind"] in {"stripe", "ship24"}:
            await db_pool.execute("UPDATE connector_configs SET health = 'degraded', health_checked_at = NULL WHERE tenant_id = %s AND id = %s", (admin.tenant_id, connector_id))
            if connector["kind"] == "stripe":
                from tools.database.jobs import enqueue_job
                await enqueue_job(admin.tenant_id, "connector_health", f"connector-health:{connector_id}:{uuid4()}", {"connector_id": str(connector_id)})
    except LookupError:
        raise HTTPException(status_code=404, detail="Connector not found") from None
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=400, detail="Invalid credentials") from None
    except Exception:
        raise HTTPException(status_code=503, detail="Credential vault unavailable") from None
    return {"ok": True}


@router.post("/rotate")
async def rotate_credentials(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Rotate the tenant data key and all of its secrets."""
    _admin(admin)
    try:
        await rotate_tenant_secrets(admin.tenant_id)
    except Exception:
        raise HTTPException(status_code=503, detail="Credential vault unavailable") from None
    return {"ok": True}


@router.post("/{connector_id}/test/{ticket_id}")
async def test_connector(connector_id: UUID, ticket_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Test with an existing tenant ticket and its verified customer."""
    _admin(admin)
    ticket = await db_pool.fetch_one("SELECT customer_id, identity_level FROM tickets WHERE tenant_id = %s AND id = %s", (admin.tenant_id, ticket_id))
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return await context_node({"tenant_id": admin.tenant_id, "ticket_id": ticket_id,
                               "customer_id": ticket["customer_id"], "identity_level": ticket["identity_level"],
                               "connector_ids": [connector_id]})


@router.post("/{connector_id}/schema/{ticket_id}")
async def suggest_schema(connector_id: UUID, ticket_id: UUID, schema: str, table: str,
                         admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Suggest columns for an allowed table without applying mappings."""
    _admin(admin)
    ticket = await db_pool.fetch_one("SELECT customer_id, identity_level FROM tickets WHERE tenant_id = %s AND id = %s", (admin.tenant_id, ticket_id))
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return await context_node({"tenant_id": admin.tenant_id, "ticket_id": ticket_id,
                               "customer_id": ticket["customer_id"], "identity_level": ticket["identity_level"],
                               "connector_ids": [connector_id],
                               "connector_schema_helper": {"schema": schema, "table": table}})


@router.post("/{connector_id}/post-preview/{ticket_id}")
async def preview_post(connector_id: UUID, ticket_id: UUID, operation: str = "",
                       admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Prepare one reviewable POST without contacting the external system."""
    _admin(admin)
    try:
        return await prepare_post(admin.tenant_id, connector_id, ticket_id, operation)
    except ApprovalError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except Exception:
        raise HTTPException(status_code=503, detail="Connector approval unavailable") from None


@router.post("/post-approvals/{approval_id}/execute")
async def approve_post(approval_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Approve one POST attempt for the current tenant."""
    _admin(admin)
    try:
        return await execute_approved_post(admin.tenant_id, approval_id, admin.admin_id)
    except ApprovalError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except Exception:
        raise HTTPException(status_code=503, detail="Connector approval unavailable") from None


@router.get("/post-approvals/{approval_id}")
async def post_approval_status(approval_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Expose safe status information for operator recovery."""
    _admin(admin)
    row = await db_pool.fetch_one("""SELECT id, status, created_at, claimed_at, expires_at FROM connector_post_approvals
                                    WHERE tenant_id = %s AND id = %s""", (admin.tenant_id, approval_id))
    if not row:
        raise HTTPException(status_code=404, detail="Approval not found")
    return row


@router.get("/post-approvals")
async def list_post_approvals(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """List recent approval states for operator recovery."""
    _admin(admin)
    rows = await db_pool.fetch_all("""SELECT id, connector_id, ticket_id, operation, status, created_at, claimed_at, expires_at
                                    FROM connector_post_approvals WHERE tenant_id = %s
                                    ORDER BY created_at DESC LIMIT 50""", (admin.tenant_id,))
    return {"approvals": rows}


@router.get("/{connector_id}/hubspot-properties")
async def hubspot_properties(connector_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    _admin(admin)
    from connectors.provider_tokens import access_token
    from connectors.hubspot_clients import HubSpotReadClient
    try:
        token = await access_token(admin.tenant_id, connector_id, "hubspot")
        result = await HubSpotReadClient(token).contact_properties()
        properties = [{"name": str(p["name"])[:100], "label": str(p.get("label") or p["name"])[:120],
                       "type": str(p.get("type") or "")[:30]}
                      for p in result.get("results", []) if p.get("name") and not p.get("archived")]
        return {"properties": properties[:500]}
    except Exception:
        raise HTTPException(status_code=503, detail="HubSpot properties unavailable") from None


@router.get("/crm/writebacks")
async def crm_writebacks(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    _admin(admin)
    rows = await db_pool.fetch_all("""SELECT ticket_id, connector_id, status, created_at, updated_at
        FROM crm_writebacks WHERE tenant_id = %s AND status <> 'sent' ORDER BY updated_at DESC LIMIT 100""", (admin.tenant_id,))
    dead = await db_pool.fetch_all("""SELECT id, job_type, failed_at, last_error FROM dead_letter_jobs
        WHERE tenant_id = %s AND job_type = 'crm_note' ORDER BY failed_at DESC LIMIT 100""", (admin.tenant_id,))
    return {"writebacks": rows, "dead_letters": dead}


class CRMReconciliation(BaseModel):
    outcome: str
    note_id: str | None = None


@router.post("/crm/writebacks/{ticket_id}/{connector_id}/reconcile")
async def reconcile_crm_writeback(ticket_id: UUID, connector_id: UUID, body: CRMReconciliation,
                                  admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Record an operator's verified remote result or requeue a confirmed absence."""
    _admin(admin)
    if body.outcome not in {"present", "absent"} or (body.outcome == "present" and not re.fullmatch(r"[0-9]{1,100}", body.note_id or "")):
        raise HTTPException(status_code=400, detail="Invalid reconciliation")
    async with db_pool.get_db_connection() as conn, conn.transaction():
        result = await conn.execute("""SELECT status FROM crm_writebacks WHERE tenant_id = %s AND ticket_id = %s
            AND connector_id = %s AND (status IN ('uncertain', 'dead_letter') OR (status = 'claimed' AND updated_at < now() - interval '10 minutes')) FOR UPDATE""", (admin.tenant_id, ticket_id, connector_id))
        if not await result.fetchone():
            raise HTTPException(status_code=409, detail="Writeback is not awaiting reconciliation")
        if body.outcome == "present":
            await conn.execute("""UPDATE crm_writebacks SET status = 'sent', note_id = %s, updated_at = now(), reconciled_by = %s, reconciled_at = now(), reconciliation = 'present'
                WHERE tenant_id = %s AND ticket_id = %s AND connector_id = %s""", (body.note_id, admin.admin_id, admin.tenant_id, ticket_id, connector_id))
        else:
            result = await conn.execute("""SELECT payload FROM dead_letter_jobs WHERE tenant_id = %s AND job_type = 'crm_note'
                AND payload->>'ticket_id' = %s AND payload->>'connector_id' = %s ORDER BY failed_at DESC LIMIT 1""",
                (admin.tenant_id, str(ticket_id), str(connector_id)))
            dead = await result.fetchone()
            if not dead:
                result = await conn.execute("""SELECT id, payload FROM jobs WHERE tenant_id = %s AND job_type = 'crm_note'
                    AND payload->>'ticket_id' = %s AND payload->>'connector_id' = %s AND status = 'processing'
                    AND updated_at < now() - interval '10 minutes' FOR UPDATE""", (admin.tenant_id, str(ticket_id), str(connector_id)))
                dead = await result.fetchone()
                if not dead:
                    raise HTTPException(status_code=409, detail="Original note job not found or still active")
                await conn.execute("DELETE FROM jobs WHERE tenant_id = %s AND id = %s", (admin.tenant_id, dead["id"]))
            await conn.execute("""UPDATE crm_writebacks SET status = 'retryable', updated_at = now(), reconciled_by = %s, reconciled_at = now(), reconciliation = 'absent'
                WHERE tenant_id = %s AND ticket_id = %s AND connector_id = %s""", (admin.admin_id, admin.tenant_id, ticket_id, connector_id))
            await conn.execute("""INSERT INTO jobs (tenant_id, job_type, idempotency_key, payload, status, max_attempts)
                VALUES (%s, 'crm_note', %s, %s, 'pending', 3)""", (admin.tenant_id, f"crm-reconcile:{ticket_id}:{connector_id}:{uuid4()}", Jsonb(dead["payload"])))
    return {"ok": True}


@router.post("/crm/dead-letters/{job_id}/retry")
async def retry_unattempted_crm_job(job_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Retry only when no ambiguous write is recorded for the original job."""
    _admin(admin)
    async with db_pool.get_db_connection() as conn, conn.transaction():
        result = await conn.execute("""SELECT payload FROM dead_letter_jobs WHERE tenant_id = %s AND id = %s
            AND job_type = 'crm_note' FOR UPDATE""", (admin.tenant_id, job_id))
        dead = await result.fetchone()
        if not dead:
            raise HTTPException(status_code=404, detail="Dead letter not found")
        payload = dead["payload"]
        result = await conn.execute("""SELECT status FROM crm_writebacks WHERE tenant_id = %s AND ticket_id = %s
            AND connector_id = %s FOR UPDATE""", (admin.tenant_id, payload.get("ticket_id"), payload.get("connector_id")))
        claim = await result.fetchone()
        if claim and claim["status"] != "retryable":
            raise HTTPException(status_code=409, detail="Reconcile the writeback before retrying")
        await conn.execute("""INSERT INTO jobs (tenant_id, job_type, idempotency_key, payload, status, max_attempts)
            VALUES (%s, 'crm_note', %s, %s, 'pending', 3)""", (admin.tenant_id, f"crm-retry:{job_id}:{uuid4()}", Jsonb(payload)))
    return {"ok": True}
