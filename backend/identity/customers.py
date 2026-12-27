"""Tenant-scoped customer profile operations."""

from uuid import UUID

from identity.resolver import normalize_identifier
from tools import db_pool


async def create_customer(tenant_id: UUID, display_name: str, kind: str, value: str, system: str = "") -> UUID:
    """Create a customer and its first identifier together."""
    value, system = normalize_identifier(kind, value, system)
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("INSERT INTO customers (tenant_id, display_name) VALUES (%s, %s) RETURNING id", (tenant_id, display_name))
                customer_id = (await cur.fetchone())["id"]
                await cur.execute(
                    "INSERT INTO customer_identifiers (tenant_id, customer_id, type, system, value) VALUES (%s, %s, %s, %s, %s)",
                    (tenant_id, customer_id, kind, system, value),
                )
                return customer_id


async def merge_customers(tenant_id: UUID, source_id: UUID, target_id: UUID, merged_by: str) -> None:
    """Move one active customer into another in one transaction."""
    if source_id == target_id:
        raise ValueError("Cannot merge a customer into itself")
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT id, merged_into_id FROM customers WHERE tenant_id = %s AND id = ANY(%s) ORDER BY id FOR UPDATE",
                    (tenant_id, [source_id, target_id]),
                )
                rows = await cur.fetchall()
                if len(rows) != 2 or any(row["merged_into_id"] for row in rows):
                    raise ValueError("Customers must be active and belong to this tenant")
                await cur.execute("UPDATE customer_identifiers SET customer_id = %s WHERE tenant_id = %s AND customer_id = %s", (target_id, tenant_id, source_id))
                moved_identifiers = cur.rowcount
                await cur.execute("UPDATE tickets SET customer_id = %s WHERE tenant_id = %s AND customer_id = %s", (target_id, tenant_id, source_id))
                moved_tickets = cur.rowcount
                await cur.execute("UPDATE customers SET merged_into_id = %s WHERE tenant_id = %s AND id = %s", (target_id, tenant_id, source_id))
                await cur.execute(
                    """INSERT INTO customer_merges (tenant_id, source_id, target_id, merged_by, moved_identifiers, moved_tickets)
                       VALUES (%s, %s, %s, %s, %s, %s)""",
                    (tenant_id, source_id, target_id, merged_by, moved_identifiers, moved_tickets),
                )
