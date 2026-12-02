from typing import Any
from uuid import UUID

from tools.db_pool import fetch_one, insert_and_return_id
from utils.auth import hash_password
from utils.resilience import with_resilience


@with_resilience()
async def create_tenant_admin(
    tenant_id: UUID,
    email: str,
    password: str,
    name: str,
    role: str = "admin",
) -> UUID:
    """Create a tenant admin with a scrypt-hashed password."""
    pw_hash = hash_password(password)
    return await insert_and_return_id(
        """
        INSERT INTO tenant_admins (tenant_id, email, password_hash, name, role)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id
        """,
        (tenant_id, email.strip().lower(), pw_hash, name, role),
    )


@with_resilience()
async def get_admin_by_email(email: str) -> dict[str, Any] | None:
    """Look up a tenant admin by email."""
    return await fetch_one(
        """
        SELECT id, tenant_id, email, password_hash, name, role, created_at
        FROM tenant_admins
        WHERE email = %s
        """,
        (email.strip().lower(),),
    )
