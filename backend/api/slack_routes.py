"""Slack router: connect flow, settings, status, HTTP webhooks, and interactions."""

import json
import logging
import re
from urllib.parse import parse_qs, urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

from config.slack_config import SLACK_BOT_SCOPES, get_dashboard_url, get_slack_settings
from integrations.slack.adapter import verify_slack_signature
from integrations.slack.client import (
    SlackApiError,
    SlackChannelError,
    SlackNeedsReauth,
    SlackRateLimited,
    encrypt_slack_token,
    get_slack_client,
)
from integrations.slack.oauth_state import create_oauth_state, verify_oauth_state
from services.slack_handlers import (
    handle_slack_event_payload,
    handle_slack_interaction_payload,
)
from tools.database.slack import (
    consume_oauth_state,
    create_oauth_state as store_oauth_state,
    disconnect_slack_integration,
    get_active_slack_integration_by_team_other_tenant,
    get_latest_slack_integration,
    update_slack_integration_settings,
    upsert_slack_integration,
)
from tools import db_pool
from utils.auth import AuthenticatedAdmin, get_current_admin

logger = logging.getLogger(__name__)

router = APIRouter()

REVIEW_CHANNEL_RE = re.compile(r"^[CG][A-Z0-9]+$")
SLACK_USER_ID_RE = re.compile(r"^[UW][A-Z0-9]+$")


class SlackSettingsRequest(BaseModel):
    review_channel_id: str | None = None
    approver_slack_user_ids: list[str] | None = None


def _require_enabled():
    settings = get_slack_settings()
    if not settings.enabled:
        raise HTTPException(status_code=503, detail="Slack integration is not enabled.")
    return settings


def _dashboard_redirect(query: str) -> RedirectResponse:
    return RedirectResponse(url=f"{get_dashboard_url()}/settings/integrations?{query}", status_code=302)


@router.get("/integrations/slack/connect")
async def start_slack_connect(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Create a signed OAuth state for the logged-in admin's tenant and return the authorize URL."""
    settings = _require_enabled()
    state, nonce, expires_at = create_oauth_state(admin.tenant_id, admin.admin_id)
    await store_oauth_state(
        nonce=nonce,
        tenant_id=admin.tenant_id,
        admin_id=admin.admin_id,
        expires_at=expires_at,
    )
    query = urlencode(
        {
            "client_id": settings.client_id,
            "scope": settings.authorize_scope,
            "redirect_uri": settings.redirect_uri,
            "state": state,
        }
    )
    return {"authorize_url": f"https://slack.com/oauth/v2/authorize?{query}"}


@router.get("/integrations/slack/callback")
async def slack_oauth_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    """Public OAuth callback protected by the signed state (and single-use nonce)."""
    settings = _require_enabled()

    if error:
        return _dashboard_redirect("slack_error=denied")

    try:
        claims = verify_oauth_state(state or "")
    except ValueError:
        return _dashboard_redirect("slack_error=invalid_state")

    consumed = await consume_oauth_state(claims["nonce"])
    if not consumed:
        return _dashboard_redirect("slack_error=invalid_state")
    if str(consumed["tenant_id"]) != claims["tenant_id"] or str(consumed["admin_id"]) != claims["admin_id"]:
        return _dashboard_redirect("slack_error=invalid_state")

    tenant_id: UUID = consumed["tenant_id"]

    if not code:
        return _dashboard_redirect("slack_error=exchange_failed")

    client = get_slack_client()
    try:
        oauth = await client.oauth_exchange(
            code=code,
            redirect_uri=settings.redirect_uri,
            client_id=settings.client_id,
            client_secret=settings.client_secret,
        )
    except Exception:
        # Never log the authorization code.
        return _dashboard_redirect("slack_error=exchange_failed")

    team = oauth.get("team") or {}
    team_id = str(team.get("id") or "").strip()
    team_name = str(team.get("name") or "").strip()
    access_token = str(oauth.get("access_token") or "").strip()
    bot_user_id = str(oauth.get("bot_user_id") or "").strip()
    granted_scopes = {s.strip() for s in str(oauth.get("scope") or "").split(",") if s.strip()}
    installer_user_id = str((oauth.get("authed_user") or {}).get("id") or "").strip()

    if not team_id or not access_token:
        return _dashboard_redirect("slack_error=exchange_failed")

    if not set(SLACK_BOT_SCOPES).issubset(granted_scopes):
        return _dashboard_redirect("slack_error=missing_scopes")

    taken = await get_active_slack_integration_by_team_other_tenant(team_id, tenant_id)
    if taken:
        return _dashboard_redirect("slack_error=workspace_taken")

    encrypted_token = encrypt_slack_token(access_token)
    try:
        await upsert_slack_integration(
            tenant_id=tenant_id,
            team_id=team_id,
            team_name=team_name or team_id,
            encrypted_token=encrypted_token,
            bot_user_id=bot_user_id,
            scopes=sorted(granted_scopes),
            installer_user_id=installer_user_id,
        )
    except Exception:
        # A unique partial-index race on active (provider, external_account_id) means another tenant won.
        logger.warning("Slack connect failed after workspace check | tenant_id=%s team_id=%s", tenant_id, team_id)
        return _dashboard_redirect("slack_error=workspace_taken")

    logger.info("Slack connected | tenant_id=%s team_id=%s", tenant_id, team_id)
    return _dashboard_redirect("slack=connected")


@router.post("/integrations/slack/disconnect")
async def disconnect_slack(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Revoke the bot token (best effort), mark disconnected, wipe the stored token."""
    row = await get_latest_slack_integration(admin.tenant_id)
    if not row:
        raise HTTPException(status_code=404, detail="Slack integration not found.")

    try:
        if row.get("status") == "active":
            await get_slack_client().auth_revoke(row["id"])
    except Exception:
        logger.info("Slack auth.revoke failed during disconnect; continuing", exc_info=False)

    await disconnect_slack_integration(row["id"], admin.tenant_id)
    return {"ok": True, "status": "disconnected"}


@router.patch("/integrations/slack/settings")
async def update_slack_settings(
    body: SlackSettingsRequest,
    admin: AuthenticatedAdmin = Depends(get_current_admin),
):
    """Update review channel id and approver Slack user ids for the tenant's Slack integration."""
    row = await get_latest_slack_integration(admin.tenant_id)
    if not row:
        raise HTTPException(status_code=404, detail="Slack integration not found.")

    meta = row.get("metadata") or {}
    review_channel = meta.get("review_channel_id")
    approvers = list(meta.get("approver_slack_user_ids") or [])

    if "review_channel_id" in body.model_fields_set:
        raw_channel = (body.review_channel_id or "").strip()
        if raw_channel:
            if not REVIEW_CHANNEL_RE.fullmatch(raw_channel):
                raise HTTPException(status_code=422, detail="review_channel_id must match ^[CG][A-Z0-9]+$.")
            review_channel = raw_channel
        else:
            review_channel = None

    if "approver_slack_user_ids" in body.model_fields_set:
        raw_approvers = body.approver_slack_user_ids or []
        cleaned = []
        for uid in raw_approvers:
            value = str(uid).strip()
            if not value:
                continue
            if not SLACK_USER_ID_RE.fullmatch(value):
                raise HTTPException(
                    status_code=422,
                    detail=f"Approver id '{value}' must match ^[UW][A-Z0-9]+$.",
                )
            if value not in cleaned:
                cleaned.append(value)
        approvers = cleaned

    await update_slack_integration_settings(
        integration_id=row["id"],
        tenant_id=admin.tenant_id,
        review_channel_id=review_channel,
        approver_slack_user_ids=approvers,
    )
    return {
        "ok": True,
        "review_channel_id": review_channel,
        "approver_slack_user_ids": approvers,
    }


@router.post("/integrations/slack/test-review-channel")
async def test_slack_review_channel(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Post a test message to the configured review channel."""
    row = await get_latest_slack_integration(admin.tenant_id)
    if not row:
        raise HTTPException(status_code=404, detail="Slack integration not found.")
    if row.get("status") != "active":
        return {"ok": False, "error": "Slack is not connected. Reconnect it from the dashboard."}

    channel_id = (row.get("metadata") or {}).get("review_channel_id")
    if not channel_id:
        return {"ok": False, "error": "No review channel is configured."}

    try:
        await get_slack_client().post_message(
            integration_id=row["id"],
            channel=str(channel_id),
            text="Triax test message",
        )
    except SlackChannelError as exc:
        return {"ok": False, "error": str(exc)}
    except SlackNeedsReauth:
        return {"ok": False, "error": "Slack needs to be reconnected."}
    except SlackRateLimited as exc:
        return {"ok": False, "error": f"Slack rate limited; try again in {exc.retry_after}s."}
    except SlackApiError as exc:
        return {"ok": False, "error": f"Slack error: {exc.error}"}
    return {"ok": True}


@router.get("/integrations/slack/status")
async def slack_status(admin: AuthenticatedAdmin = Depends(get_current_admin)):
    """Return Slack connection status without ever exposing the token."""
    row = await get_latest_slack_integration(admin.tenant_id)
    if not row:
        return {
            "connected": False,
            "status": None,
            "team_name": None,
            "team_id": None,
            "connected_at": None,
            "review_channel_id": None,
            "approver_slack_user_ids": [],
            "health": None,
            "email_scope_reconnect_required": False,
        }

    meta = row.get("metadata") or {}
    status = row.get("status")
    connected = status == "active"
    health = row.get("last_error") or ("ok" if connected else status)
    scopes = row.get("scopes") or []
    if connected and "users:read.email" not in scopes:
        try:
            current_scopes = await get_slack_client().granted_scopes(row["id"])
            if current_scopes is not None:
                changed = sorted(scopes) != current_scopes
                scopes = current_scopes
                if changed:
                    await db_pool.execute(
                        "UPDATE integrations SET scopes = %s WHERE id = %s AND tenant_id = %s AND provider = 'slack'",
                        (scopes, row["id"], admin.tenant_id),
                    )
        except Exception:
            logger.warning("Unable to refresh Slack scopes for integration %s", row["id"])
    return {
        "connected": connected,
        "status": status,
        "team_name": row.get("external_name") or meta.get("team_name"),
        "team_id": row.get("external_account_id") or meta.get("team_id"),
        "connected_at": row.get("connected_at"),
        "review_channel_id": meta.get("review_channel_id"),
        "approver_slack_user_ids": list(meta.get("approver_slack_user_ids") or []),
        "health": health,
        "email_scope_reconnect_required": "users:read.email" not in scopes,
    }


@router.post("/webhooks/slack/events")
async def slack_events_webhook(request: Request):
    """Slack Events HTTP webhook (used when Socket Mode is off)."""
    from api.request_limits import read_inbound_envelope

    raw_body = await read_inbound_envelope(request)
    if not verify_slack_signature(dict(request.headers), raw_body):
        raise HTTPException(status_code=401, detail="Invalid Slack signature.")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception:
        return {"ok": True}

    try:
        return await handle_slack_event_payload(payload)
    except Exception:
        logger.exception("Failed to persist Slack event; Slack should retry")
        raise HTTPException(status_code=500, detail="Failed to persist Slack event.")


@router.post("/webhooks/slack/interactions")
async def slack_interactions_webhook(request: Request):
    """Slack Block Kit buttons and reject modal submissions over HTTP (signature verified)."""
    raw_body = await request.body()
    if not verify_slack_signature(dict(request.headers), raw_body):
        raise HTTPException(status_code=401, detail="Invalid Slack signature.")

    try:
        form = parse_qs(raw_body.decode("utf-8"))
        payload = json.loads((form.get("payload") or ["{}"])[0])
        if not isinstance(payload, dict):
            return {"ok": True}
    except Exception:
        return {"ok": True}

    body = await handle_slack_interaction_payload(payload, signed_http=True)
    if body is None:
        return Response(status_code=200)
    return JSONResponse(status_code=200, content=body)
