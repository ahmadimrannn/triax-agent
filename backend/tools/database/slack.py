"""Database helpers for the Slack connect flow, review messages, and OAuth states."""

import logging
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg.types.json import Json

from tools import db_pool
from utils.resilience import with_resilience

logger = logging.getLogger(__name__)

_INTEGRATION_COLUMNS = """
    id, tenant_id, provider, status, external_account_id, external_name,
    scopes, metadata, last_error, connected_at, disconnected_at, updated_at
"""


@with_resilience()
async def get_active_slack_integration_by_team_id(team_id: str) -> dict[str, Any] | None:
    """Resolve a Slack team_id to its active integration row (tenant is read from this row)."""
    if not team_id:
        return None
    return await db_pool.fetch_one(
        f"""
        SELECT {_INTEGRATION_COLUMNS}
        FROM integrations
        WHERE provider = 'slack'
          AND status = 'active'
          AND tenant_id IS NOT NULL
          AND (external_account_id = %s OR metadata->>'team_id' = %s)
        ORDER BY updated_at DESC
        LIMIT 1
        """,
        (team_id, team_id),
    )


@with_resilience()
async def get_active_slack_integration_by_team_other_tenant(team_id: str, tenant_id: UUID) -> dict[str, Any] | None:
    """Find an active Slack integration for team_id owned by a different tenant."""
    if not team_id:
        return None
    return await db_pool.fetch_one(
        f"""
        SELECT {_INTEGRATION_COLUMNS}
        FROM integrations
        WHERE provider = 'slack'
          AND status = 'active'
          AND tenant_id <> %s
          AND external_account_id = %s
        LIMIT 1
        """,
        (tenant_id, team_id),
    )


@with_resilience()
async def get_slack_integration_by_id(integration_id: UUID) -> dict[str, Any] | None:
    """Fetch a Slack integration row by id (any status) without its token."""
    return await db_pool.fetch_one(
        f"""
        SELECT {_INTEGRATION_COLUMNS}
        FROM integrations
        WHERE id = %s AND provider = 'slack' AND tenant_id IS NOT NULL
        """,
        (integration_id,),
    )


@with_resilience()
async def get_latest_slack_integration(tenant_id: UUID) -> dict[str, Any] | None:
    """Fetch the tenant's Slack integration row, preferring the active one."""
    return await db_pool.fetch_one(
        f"""
        SELECT {_INTEGRATION_COLUMNS}
        FROM integrations
        WHERE tenant_id = %s AND provider = 'slack'
        ORDER BY CASE WHEN status = 'active' THEN 0 ELSE 1 END, updated_at DESC
        LIMIT 1
        """,
        (tenant_id,),
    )


@with_resilience()
async def get_slack_integration_for_tenant_team(tenant_id: UUID, team_id: str) -> dict[str, Any] | None:
    """Fetch this tenant's existing Slack row for a workspace so reconnect can update it in place."""
    return await db_pool.fetch_one(
        f"""
        SELECT {_INTEGRATION_COLUMNS}
        FROM integrations
        WHERE tenant_id = %s AND provider = 'slack' AND external_account_id = %s
        LIMIT 1
        """,
        (tenant_id, team_id),
    )


@with_resilience()
async def upsert_slack_integration(
    *,
    tenant_id: UUID,
    team_id: str,
    team_name: str,
    encrypted_token: str,
    bot_user_id: str,
    scopes: list[str],
    installer_user_id: str,
) -> UUID:
    """
    Insert or reconnect a tenant's Slack integration row, keeping review settings and approvers.
    Returns the integration row id.
    """
    existing = await get_slack_integration_for_tenant_team(tenant_id, team_id)
    existing_meta = (existing or {}).get("metadata") or {}
    approvers = list(existing_meta.get("approver_slack_user_ids") or [])
    if installer_user_id and installer_user_id not in approvers:
        approvers.append(installer_user_id)

    metadata: dict[str, Any] = {
        **existing_meta,
        "team_id": team_id,
        "team_name": team_name,
        "bot_user_id": bot_user_id,
        "scopes": scopes,
        "approver_slack_user_ids": approvers,
    }
    metadata.setdefault("review_channel_id", None)

    row = await db_pool.fetch_one(
        """
        INSERT INTO integrations (
            tenant_id, provider, status, external_account_id, external_name,
            access_token_encrypted, scopes, metadata, connected_at, disconnected_at,
            last_error, updated_at
        )
        VALUES (%s, 'slack', 'active', %s, %s, %s, %s, %s, now(), NULL, NULL, now())
        ON CONFLICT (tenant_id, provider, external_account_id) DO UPDATE SET
            status = 'active',
            external_name = EXCLUDED.external_name,
            access_token_encrypted = EXCLUDED.access_token_encrypted,
            scopes = EXCLUDED.scopes,
            metadata = EXCLUDED.metadata,
            connected_at = now(),
            disconnected_at = NULL,
            last_error = NULL,
            updated_at = now()
        RETURNING id, tenant_id
        """,
        (
            tenant_id,
            team_id,
            team_name,
            encrypted_token,
            scopes,
            Json(metadata),
        ),
    )
    return row["id"]


@with_resilience()
async def disconnect_slack_integration(integration_id: UUID, tenant_id: UUID) -> bool:
    """Mark an integration disconnected, wipe its token, keep the row."""
    rows = await db_pool.fetch_all(
        """
        UPDATE integrations
        SET status = 'disconnected',
            access_token_encrypted = NULL,
            disconnected_at = now(),
            last_error = NULL,
            updated_at = now()
        WHERE id = %s AND tenant_id = %s AND provider = 'slack'
        RETURNING id
        """,
        (integration_id, tenant_id),
    )
    return len(rows) > 0


@with_resilience()
async def mark_slack_integration_disconnected(integration_id: UUID, tenant_id: UUID, reason: str | None = None) -> bool:
    """Set status=disconnected and wipe the token without calling Slack (used for app_uninstalled/tokens_revoked)."""
    rows = await db_pool.fetch_all(
        """
        UPDATE integrations
        SET status = 'disconnected',
            access_token_encrypted = NULL,
            disconnected_at = now(),
            last_error = %s,
            updated_at = now()
        WHERE id = %s AND tenant_id = %s AND provider = 'slack'
        RETURNING id
        """,
        (reason, integration_id, tenant_id),
    )
    return len(rows) > 0


@with_resilience()
async def update_slack_integration_settings(
    *,
    integration_id: UUID,
    tenant_id: UUID,
    review_channel_id: str | None,
    approver_slack_user_ids: list[str],
) -> dict[str, Any] | None:
    """Update review channel and approver list inside integrations.metadata."""
    payload = {
        "review_channel_id": review_channel_id,
        "approver_slack_user_ids": approver_slack_user_ids,
    }
    return await db_pool.fetch_one(
        """
        UPDATE integrations
        SET metadata = COALESCE(metadata, '{}'::jsonb) || %s::jsonb,
            updated_at = now()
        WHERE id = %s AND tenant_id = %s AND provider = 'slack'
        RETURNING id, metadata
        """,
        (Json(payload), integration_id, tenant_id),
    )


@with_resilience()
async def create_oauth_state(
    *,
    nonce: str,
    tenant_id: UUID,
    admin_id: UUID,
    expires_at: datetime,
) -> None:
    await db_pool.execute(
        """
        INSERT INTO oauth_states (nonce, tenant_id, provider, admin_id, expires_at)
        VALUES (%s, %s, 'slack', %s, %s)
        """,
        (nonce, tenant_id, admin_id, expires_at),
    )


@with_resilience()
async def consume_oauth_state(nonce: str) -> dict[str, Any] | None:
    """Atomically consume a nonce exactly once. Returns tenant_id/admin_id or None."""
    return await db_pool.fetch_one(
        """
        UPDATE oauth_states
        SET used_at = now()
        WHERE nonce = %s AND provider = 'slack'
          AND used_at IS NULL
          AND expires_at > now()
        RETURNING tenant_id, admin_id
        """,
        (nonce,),
    )


@with_resilience()
async def upsert_slack_channel_resource(
    *,
    tenant_id: UUID,
    integration_id: UUID,
    channel_id: str,
    channel_name: str,
) -> UUID:
    """Resolve the integration_resources row for a Slack channel and return its UUID."""
    row = await db_pool.fetch_one(
        """
        INSERT INTO integration_resources (
            tenant_id, integration_id, resource_type, provider_resource_id, name, is_active, metadata
        )
        VALUES (%s, %s, 'slack_channel', %s, %s, true, '{}'::jsonb)
        ON CONFLICT (integration_id, resource_type, provider_resource_id) DO UPDATE SET
            name = EXCLUDED.name,
            is_active = true,
            updated_at = now()
        RETURNING id
        """,
        (tenant_id, integration_id, channel_id, channel_name or channel_id),
    )
    return row["id"]


@with_resilience()
async def upsert_slack_review_message(
    *,
    ticket_id: UUID,
    tenant_id: UUID,
    integration_id: UUID,
    channel_id: str,
    message_ts: str,
) -> None:
    await db_pool.execute(
        """
        INSERT INTO slack_review_messages (
            ticket_id, tenant_id, integration_id, channel_id, message_ts
        )
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (ticket_id) DO UPDATE SET
            integration_id = EXCLUDED.integration_id,
            channel_id = EXCLUDED.channel_id,
            message_ts = EXCLUDED.message_ts,
            last_updated_at = now()
        """,
        (ticket_id, tenant_id, integration_id, channel_id, message_ts),
    )


@with_resilience()
async def get_slack_review_message(ticket_id: UUID, tenant_id: UUID) -> dict[str, Any] | None:
    return await db_pool.fetch_one(
        """
        SELECT id, ticket_id, tenant_id, integration_id, channel_id, message_ts, created_at, last_updated_at
        FROM slack_review_messages
        WHERE ticket_id = %s AND tenant_id = %s
        """,
        (ticket_id, tenant_id),
    )


@with_resilience()
async def touch_slack_review_message(ticket_id: UUID, tenant_id: UUID) -> None:
    await db_pool.execute(
        """
        UPDATE slack_review_messages
        SET last_updated_at = now()
        WHERE ticket_id = %s AND tenant_id = %s
        """,
        (ticket_id, tenant_id),
    )
