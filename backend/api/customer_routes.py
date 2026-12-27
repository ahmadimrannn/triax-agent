"""Admin routes for tenant customer profiles."""

from uuid import UUID
import re

from fastapi import APIRouter, Depends, HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field

from identity.customers import create_customer, merge_customers
from tools import db_pool
from utils.auth import AuthenticatedAdmin, get_current_admin
from utils.crypto import encrypt_credentials

router = APIRouter()


class CustomerCreate(BaseModel):
    """Describe a customer and its first identifier."""

    display_name: str = Field(default="", max_length=200)
    type: str
    value: str = Field(min_length=1, max_length=320)
    system: str = Field(default="", max_length=100)


class CustomerMerge(BaseModel):
    """Name the destination for a manual merge."""

    target_id: UUID


class CustomerWebhookConfig(BaseModel):
    """Describe the tenant's signed customer webhook."""

    system: str = Field(min_length=1, max_length=100)
    secret: str = Field(min_length=32, max_length=512)


@router.put("/dashboard/customer-webhook")
async def configure_customer_webhook(body: CustomerWebhookConfig, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Save one tenant-specific webhook secret without returning it."""
    system = body.system.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", system):
        raise HTTPException(status_code=400, detail="Invalid webhook system")
    encrypted = encrypt_credentials({"webhook_secret": body.secret})
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"customer-webhook:{admin.tenant_id}",))
                await cur.execute("UPDATE integrations SET status = 'disconnected' WHERE tenant_id = %s AND provider = 'webhook' AND status = 'active'", (admin.tenant_id,))
                await cur.execute(
                    """INSERT INTO integrations (tenant_id, provider, external_account_id, status, refresh_token_encrypted)
                       VALUES (%s, 'webhook', %s, 'active', %s)
                       ON CONFLICT (tenant_id, provider, external_account_id) DO UPDATE
                       SET status = 'active', refresh_token_encrypted = EXCLUDED.refresh_token_encrypted, updated_at = now()""",
                    (admin.tenant_id, system, encrypted),
                )
    return {"ok": True, "system": system}


@router.get("/dashboard/customers")
async def list_customers(q: str = "", admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Search active customers within the admin tenant."""
    term = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = await db_pool.fetch_all(
        """SELECT c.id, c.display_name, c.created_at,
                  COALESCE(array_agg(i.value ORDER BY i.value) FILTER (WHERE i.type = 'email'), '{}') AS emails
           FROM customers c LEFT JOIN customer_identifiers i ON i.tenant_id = c.tenant_id AND i.customer_id = c.id
           WHERE c.tenant_id = %s AND c.merged_into_id IS NULL
             AND (%s = '' OR c.display_name ILIKE %s OR EXISTS (
                 SELECT 1 FROM customer_identifiers s WHERE s.tenant_id = c.tenant_id AND s.customer_id = c.id
                   AND s.type = 'email' AND s.value ILIKE %s))
           GROUP BY c.id ORDER BY c.created_at DESC LIMIT 100""",
        (admin.tenant_id, term, f"%{term}%", f"%{term}%"),
    )
    return {"customers": rows}


@router.post("/dashboard/customers", status_code=201)
async def add_customer(body: CustomerCreate, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Create a customer within the admin tenant."""
    try:
        customer_id = await create_customer(admin.tenant_id, body.display_name.strip(), body.type, body.value, body.system)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except UniqueViolation as exc:
        raise HTTPException(status_code=409, detail="Identifier already exists") from exc
    return {"id": customer_id}


@router.get("/dashboard/customers/{customer_id}")
async def get_customer(customer_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Show a customer, following any manual merges."""
    row = await db_pool.fetch_one(
        """WITH RECURSIVE chain AS (
              SELECT id, tenant_id, display_name, created_at, merged_into_id, ARRAY[id] AS seen
              FROM customers WHERE tenant_id = %s AND id = %s
              UNION ALL
              SELECT c.id, c.tenant_id, c.display_name, c.created_at, c.merged_into_id, chain.seen || c.id
              FROM customers c JOIN chain ON c.id = chain.merged_into_id AND c.tenant_id = chain.tenant_id
              WHERE NOT c.id = ANY(chain.seen))
           SELECT id, display_name, created_at FROM chain WHERE merged_into_id IS NULL""",
        (admin.tenant_id, customer_id),
    )
    if not row:
        raise HTTPException(status_code=404, detail="Customer not found")
    identifiers = await db_pool.fetch_all(
        "SELECT type, system, value FROM customer_identifiers WHERE tenant_id = %s AND customer_id = %s ORDER BY type, value",
        (admin.tenant_id, row["id"]),
    )
    tickets = await db_pool.fetch_all(
        """SELECT id, subject, status, identity_level, identity_reason, created_at FROM tickets
           WHERE tenant_id = %s AND customer_id = %s ORDER BY created_at DESC LIMIT 100""",
        (admin.tenant_id, row["id"]),
    )
    return {"customer": row, "identifiers": identifiers, "tickets": tickets}


@router.post("/dashboard/customers/{customer_id}/merge")
async def merge_customer(customer_id: UUID, body: CustomerMerge, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Merge two active customers in the admin tenant."""
    try:
        await merge_customers(admin.tenant_id, customer_id, body.target_id, str(admin.email))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "target_id": body.target_id}
