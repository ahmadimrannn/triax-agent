import logging
from typing import Any
from uuid import UUID

from psycopg.types.json import Json

from tools.db_pool import execute, fetch_one
from utils.crypto import decrypt_credentials, encrypt_credentials
from utils.resilience import with_resilience

logger = logging.getLogger(__name__)


@with_resilience()
async def upsert_integration(
    tenant_id: UUID,
    provider: str,
    external_account_id: str,
    access_token: str | None,
    refresh_token_payload: dict[str, Any],
    scopes: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
    sync_state: dict[str, Any] | None = None,
    external_name: str | None = None,
    status: str = "active",
) -> None:
    """Encrypt tokens and upsert an integration record for (tenant_id, provider, external_account_id)."""
    access_encrypted = encrypt_credentials({"access_token": access_token}) if access_token else None
    refresh_encrypted = encrypt_credentials(refresh_token_payload)

    await execute(
        """
        INSERT INTO integrations (
            tenant_id, provider, status, external_account_id, external_name,
            access_token_encrypted, refresh_token_encrypted, scopes, metadata, sync_state
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (tenant_id, provider, external_account_id) DO UPDATE SET
            status = EXCLUDED.status,
            external_name = COALESCE(EXCLUDED.external_name, integrations.external_name),
            access_token_encrypted = COALESCE(EXCLUDED.access_token_encrypted, integrations.access_token_encrypted),
            refresh_token_encrypted = EXCLUDED.refresh_token_encrypted,
            scopes = COALESCE(EXCLUDED.scopes, integrations.scopes),
            metadata = integrations.metadata || EXCLUDED.metadata,
            updated_at = now()
        """,
        (
            tenant_id,
            provider,
            status,
            external_account_id,
            external_name,
            access_encrypted,
            refresh_encrypted,
            scopes,
            Json(metadata or {}),
            Json(sync_state or {}),
        ),
    )


@with_resilience()
async def get_integration(tenant_id: UUID, provider: str) -> dict[str, Any] | None:
    """Fetch the active integration row for (tenant_id, provider) with decrypted credentials."""
    row = await fetch_one(
        """
        SELECT id, tenant_id, provider, status, external_account_id, external_name,
               access_token_encrypted, refresh_token_encrypted, token_expires_at,
               scopes, metadata, sync_state, last_error, last_synced_at
        FROM integrations
        WHERE tenant_id = %s AND provider = %s AND status = 'active'
        ORDER BY updated_at DESC
        LIMIT 1
        """,
        (tenant_id, provider),
    )
    if not row:
        return None

    result = dict(row)
    access_enc = result.pop("access_token_encrypted", None)
    refresh_enc = result.pop("refresh_token_encrypted", None)

    access_data = decrypt_credentials(access_enc) if access_enc else {}
    refresh_data = decrypt_credentials(refresh_enc) if refresh_enc else {}

    result["credentials"] = {
        "token": access_data.get("access_token"),
        **refresh_data,
    }
    return result


@with_resilience()
async def mark_integration_needs_reauth(tenant_id: UUID, provider: str, error_message: str) -> None:
    """Pause an active integration whose credentials can no longer authenticate."""
    await execute(
        """
        UPDATE integrations
        SET status = 'needs_reauth',
            last_error = %s,
            updated_at = now()
        WHERE tenant_id = %s AND provider = %s AND status = 'active'
        """,
        (error_message[:1000], tenant_id, provider),
    )


@with_resilience()
async def get_slack_tenant_by_team_id(team_id: str) -> UUID | None:
    """Resolve an active Slack workspace team_id to its tenant_id."""
    if not team_id:
        return None
    row = await fetch_one(
        """
        SELECT tenant_id
        FROM integrations
        WHERE provider = 'slack'
          AND status = 'active'
          AND (external_account_id = %s OR metadata->>'team_id' = %s)
        ORDER BY updated_at DESC
        LIMIT 1
        """,
        (team_id, team_id),
    )
    return row["tenant_id"] if row else None


@with_resilience()
async def ticket_exists(tenant_id: UUID, source: str, external_id: str) -> bool:
    """Return True if a ticket with (tenant_id, source, external_id) already exists."""
    row = await fetch_one(
        """
        SELECT 1
        FROM tickets
        WHERE tenant_id = %s AND source = %s AND external_id = %s
        """,
        (tenant_id, source, external_id),
    )
    return row is not None
