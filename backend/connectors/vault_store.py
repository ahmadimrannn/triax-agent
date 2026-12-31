"""Store and rotate connector secrets in tenant-scoped transactions."""

from uuid import UUID

from connectors.vault import (create_tenant_key, encrypt_secret, encrypt_write_secret,
                              decrypt_write_secret, rotate_secrets, unwrap_tenant_key)
from tools import db_pool


async def set_secret(tenant_id: UUID, connector_id: UUID, secret: bytes, *, expected_kind: str | None = None, expected_shop: str | None = None) -> int:
    """Encrypt a secret and save it without returning it to the caller."""
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"vault:{tenant_id}",))
                await cur.execute("SELECT encrypted_key FROM connector_tenant_keys WHERE tenant_id = %s FOR UPDATE", (tenant_id,))
                row = await cur.fetchone()
                if row:
                    key = unwrap_tenant_key(tenant_id, row["encrypted_key"])
                else:
                    key, wrapped = create_tenant_key(tenant_id)
                    await cur.execute("INSERT INTO connector_tenant_keys (tenant_id, encrypted_key) VALUES (%s, %s)", (tenant_id, wrapped))
                await cur.execute("SELECT kind, config FROM connector_configs WHERE tenant_id = %s AND id = %s FOR UPDATE", (tenant_id, connector_id))
                connector = await cur.fetchone()
                if not connector or (expected_kind is not None and connector["kind"] != expected_kind) or (expected_shop is not None and connector["config"].get("shop") != expected_shop):
                    raise LookupError("Connector changed during authorization")
                encrypted = encrypt_secret(tenant_id, connector_id, key, secret)
                await cur.execute("UPDATE connector_configs SET encrypted_secret = %s, health_generation = health_generation + 1 WHERE tenant_id = %s AND id = %s RETURNING health_generation", (encrypted, tenant_id, connector_id))
                updated = await cur.fetchone()
                if not updated:
                    raise LookupError("Connector not found")
                return updated["health_generation"]


async def set_write_secret(tenant_id: UUID, connector_id: UUID, secret: bytes, *, scope: str = "default") -> None:
    """Store a separate write credential without enabling writes."""
    if not secret or len(secret) > 16384 or scope not in {"default", "invoice"}:
        raise ValueError("Invalid write credential")
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"action-switch:{tenant_id}",))
                await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"vault:{tenant_id}",))
                await cur.execute("SELECT encrypted_key FROM connector_tenant_keys WHERE tenant_id = %s FOR UPDATE", (tenant_id,))
                row = await cur.fetchone()
                if row:
                    key = unwrap_tenant_key(tenant_id, row["encrypted_key"])
                else:
                    key, wrapped = create_tenant_key(tenant_id)
                    await cur.execute("INSERT INTO connector_tenant_keys (tenant_id, encrypted_key) VALUES (%s, %s)", (tenant_id, wrapped))
                await cur.execute("SELECT kind FROM connector_configs WHERE tenant_id = %s AND id = %s FOR UPDATE", (tenant_id, connector_id))
                connector = await cur.fetchone()
                if not connector or connector["kind"] not in {"stripe", "shopify"}:
                    raise LookupError("Write connector not found")
                if scope == "invoice" and connector["kind"] != "stripe":
                    raise ValueError("Invoice credentials require a Stripe connector")
                if connector["kind"] == "stripe" and not secret.startswith((b"rk_test_", b"rk_live_")):
                    raise ValueError("Stripe write credentials must be restricted keys")
                encrypted = encrypt_write_secret(tenant_id, connector_id, key, secret, scope=scope)
                query = ("UPDATE connector_configs SET invoice_write_secret = %s, invoice_write_enabled = FALSE WHERE tenant_id = %s AND id = %s"
                         if scope == "invoice" else
                         "UPDATE connector_configs SET write_secret = %s, write_enabled = FALSE WHERE tenant_id = %s AND id = %s")
                await cur.execute(query, (encrypted, tenant_id, connector_id))


async def rotate_tenant_secrets(tenant_id: UUID) -> None:
    """Replace the data key and every secret in the same transaction."""
    async with db_pool.get_db_connection() as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"action-switch:{tenant_id}",))
                await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"vault:{tenant_id}",))
                await cur.execute("SELECT encrypted_key FROM connector_tenant_keys WHERE tenant_id = %s FOR UPDATE", (tenant_id,))
                row = await cur.fetchone()
                if not row:
                    raise LookupError("Tenant vault not found")
                await cur.execute("SELECT id, encrypted_secret, write_secret, invoice_write_secret FROM connector_configs WHERE tenant_id = %s AND (encrypted_secret IS NOT NULL OR write_secret IS NOT NULL OR invoice_write_secret IS NOT NULL) FOR UPDATE", (tenant_id,))
                rows = await cur.fetchall()
                secrets = {item["id"]: item["encrypted_secret"] for item in rows if item["encrypted_secret"] is not None}
                wrapped, rotated = rotate_secrets(tenant_id, row["encrypted_key"], secrets)
                old_key = unwrap_tenant_key(tenant_id, row["encrypted_key"])
                new_key = unwrap_tenant_key(tenant_id, wrapped)
                for item in rows:
                    if item["write_secret"] is not None:
                        clear = decrypt_write_secret(tenant_id, item["id"], old_key, item["write_secret"])
                        replacement = encrypt_write_secret(tenant_id, item["id"], new_key, clear)
                        await cur.execute("UPDATE connector_configs SET write_secret = %s WHERE tenant_id = %s AND id = %s",
                                          (replacement, tenant_id, item["id"]))
                    if item["invoice_write_secret"] is not None:
                        clear = decrypt_write_secret(tenant_id, item["id"], old_key, item["invoice_write_secret"], scope="invoice")
                        replacement = encrypt_write_secret(tenant_id, item["id"], new_key, clear, scope="invoice")
                        await cur.execute("UPDATE connector_configs SET invoice_write_secret = %s WHERE tenant_id = %s AND id = %s",
                                          (replacement, tenant_id, item["id"]))
                for connector_id, encrypted in rotated.items():
                    await cur.execute("UPDATE connector_configs SET encrypted_secret = %s WHERE tenant_id = %s AND id = %s", (encrypted, tenant_id, connector_id))
                await cur.execute("UPDATE connector_tenant_keys SET encrypted_key = %s WHERE tenant_id = %s", (wrapped, tenant_id))
