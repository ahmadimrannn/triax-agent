"""Manage tenant connector settings without returning credentials."""

import json
import importlib
import os
import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from connectors.rest import RestConnector
from connectors.action_executor import ApprovalError, execute_approved_post, prepare_post
from connectors.configuration import expand_operations
from connectors.sql import SqlConnector
from connectors.vault_store import rotate_tenant_secrets, set_secret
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
        """SELECT c.id, c.name, c.kind, c.config, c.allowed_fields, c.enabled,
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
        row["healthy"] = bool(row["calls"] and row["successes"] / row["calls"] > threshold and row["circuit_state"] == "closed")
    return {"connectors": rows, "outbound_ip": os.getenv("TRIAX_OUTBOUND_IP") or None}


@router.post("", status_code=201)
async def create_connector(request: Request, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Create a connector with a default-deny field list."""
    _admin(admin)
    body = await _settings(request)
    row = await db_pool.fetch_one(
        """INSERT INTO connector_configs (tenant_id, name, kind, config, allowed_fields, enabled)
           VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
        (admin.tenant_id, body.name, body.kind, Jsonb(body.config), body.allowed_fields, body.enabled),
    )
    return {"id": row["id"]}


@router.put("/{connector_id}")
async def update_connector(connector_id: UUID, request: Request, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Update settings within the current tenant."""
    _admin(admin)
    body = await _settings(request)
    row = await db_pool.fetch_one(
        """UPDATE connector_configs SET name = %s, kind = %s, config = %s, allowed_fields = %s, enabled = %s
           WHERE tenant_id = %s AND id = %s RETURNING id""",
        (body.name, body.kind, Jsonb(body.config), body.allowed_fields, body.enabled, admin.tenant_id, connector_id),
    )
    if not row:
        raise HTTPException(status_code=404, detail="Connector not found")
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
        await set_secret(admin.tenant_id, connector_id, json.dumps(credentials).encode())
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
