from typing import Any
from uuid import UUID

from psycopg.types.json import Json

from tools.db_pool import fetch_all, fetch_one, insert_and_return_id
from utils.resilience import with_resilience


@with_resilience()
async def create_tenant(
    name: str,
    slug: str,
    config: dict[str, Any] | None = None,
    status: str = "active",
) -> UUID:
    """Create a new tenant row and return its UUID."""
    return await insert_and_return_id(
        """
        INSERT INTO tenants (name, slug, status, config)
        VALUES (%s, %s, %s, %s)
        RETURNING id
        """,
        (name, slug, status, Json(config or {})),
    )


@with_resilience()
async def get_tenant(tenant_id: UUID) -> dict[str, Any] | None:
    """Fetch a tenant record by id."""
    return await fetch_one(
        """
        SELECT id, name, slug, status, config, created_at
        FROM tenants
        WHERE id = %s
        """,
        (tenant_id,),
    )


@with_resilience()
async def get_tenant_by_slug(slug: str) -> dict[str, Any] | None:
    """Fetch a tenant record by unique slug."""
    return await fetch_one(
        """
        SELECT id, name, slug, status, config, created_at
        FROM tenants
        WHERE slug = %s
        """,
        (slug,),
    )


@with_resilience()
async def list_tenants() -> list[dict[str, Any]]:
    """List all tenants ordered by creation time."""
    return await fetch_all(
        """
        SELECT id, name, slug, status, config, created_at
        FROM tenants
        ORDER BY created_at ASC
        """
    )


@with_resilience()
async def update_tenant_config(tenant_id: UUID, config: dict[str, Any]) -> dict[str, Any] | None:
    """Replace or merge per-tenant config JSONB and return the updated tenant."""
    return await fetch_one(
        """
        UPDATE tenants
        SET config = config || %s::jsonb
        WHERE id = %s
        RETURNING id, name, slug, status, config, created_at
        """,
        (Json(config), tenant_id),
    )
