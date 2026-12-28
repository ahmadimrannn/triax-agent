"""Tenant-scoped OAuth setup for public commerce and CRM apps."""
import json
import os
import time
from urllib.parse import urlencode
from uuid import UUID

import aiohttp
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from psycopg.types.json import Jsonb

from connectors.commerce_clients import _json, validate_shop_domain
from connectors.shopify_auth import verify_callback, verify_webhook
from connectors.provider_health import mark_healthy
from connectors.vault_store import set_secret
from config.slack_config import get_dashboard_root
from integrations.slack.oauth_state import create_oauth_state, verify_oauth_state
from tools import db_pool
from utils.auth import AuthenticatedAdmin, get_current_admin

router = APIRouter(prefix="/integrations")
HUBSPOT_SCOPES = ("oauth", "crm.objects.contacts.read", "crm.objects.contacts.write",
                  "crm.objects.companies.read", "crm.objects.deals.read", "crm.objects.owners.read",
                  "crm.schemas.contacts.read")


def _env(name):
    value = os.getenv(name, "").strip()
    if not value:
        raise HTTPException(status_code=503, detail="Provider configuration unavailable")
    return value


def _admin(admin):
    if admin.role not in {"admin", "owner"}:
        raise HTTPException(status_code=403, detail="Tenant admin required")


@router.get("/{provider}/connect/{connector_id}")
async def connect(provider: str, connector_id: UUID, admin: AuthenticatedAdmin = Depends(get_current_admin)):
    _admin(admin)
    if provider not in {"shopify", "hubspot"}:
        raise HTTPException(status_code=404)
    row = await db_pool.fetch_one("SELECT config FROM connector_configs WHERE tenant_id = %s AND id = %s AND kind = %s",
                                  (admin.tenant_id, connector_id, provider))
    if not row:
        raise HTTPException(status_code=404, detail="Connector not found")
    cfg = row["config"] or {}
    if provider == "shopify":
        shop = validate_shop_domain(cfg.get("shop", ""))
        scope = ["read_orders", "read_customers", "read_products"]
        if cfg.get("request_full_history") is True:
            scope.append("read_all_orders")
        url = f"https://{shop}/admin/oauth/authorize"
        args = {"client_id": _env("SHOPIFY_CLIENT_ID"), "scope": ",".join(scope), "redirect_uri": _env("SHOPIFY_REDIRECT_URI")}
    else:
        shop = ""
        url = "https://app.hubspot.com/oauth/authorize"
        args = {"client_id": _env("HUBSPOT_CLIENT_ID"), "scope": " ".join(HUBSPOT_SCOPES), "redirect_uri": _env("HUBSPOT_REDIRECT_URI")}
    state, nonce, expires_at = create_oauth_state(admin.tenant_id, admin.admin_id)
    await db_pool.execute("""INSERT INTO oauth_states (nonce, tenant_id, admin_id, provider, expires_at, connector_id, context)
                             VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                          (nonce, admin.tenant_id, admin.admin_id, provider, expires_at, connector_id, Jsonb({"shop": shop})))
    args["state"] = state
    return {"authorize_url": url + "?" + urlencode(args)}


@router.get("/{provider}/callback")
async def callback(provider: str, request: Request):
    if provider not in {"shopify", "hubspot"}:
        raise HTTPException(status_code=404)
    params = list(request.query_params.multi_items())
    if len({key for key, _ in params}) != len(params):
        raise HTTPException(status_code=400, detail="Invalid callback")
    values = dict(params)
    try:
        if provider == "shopify" and not verify_callback(params, _env("SHOPIFY_CLIENT_SECRET")):
            raise ValueError("Invalid signature")
        claims = verify_oauth_state(values.get("state", ""))
        code = values.get("code", "")
        if not code:
            raise ValueError("Missing code")
        row = await db_pool.fetch_one("""UPDATE oauth_states SET used_at = now()
            WHERE nonce = %s AND provider = %s AND tenant_id = %s AND admin_id = %s
              AND used_at IS NULL AND expires_at > now()
            RETURNING tenant_id, connector_id, context""",
            (claims["nonce"], provider, UUID(claims["tenant_id"]), UUID(claims["admin_id"])))
        if not row:
            raise ValueError("Invalid state")
        if provider == "shopify":
            shop = validate_shop_domain(values.get("shop", ""))
            if shop != row["context"].get("shop"):
                raise ValueError("Shop mismatch")
            url = f"https://{shop}/admin/oauth/access_token"
            data = {"client_id": _env("SHOPIFY_CLIENT_ID"), "client_secret": _env("SHOPIFY_CLIENT_SECRET"),
                    "code": code, "expiring": "1"}
        else:
            url = "https://api.hubapi.com/oauth/v1/token"
            data = {"grant_type": "authorization_code", "client_id": _env("HUBSPOT_CLIENT_ID"),
                    "client_secret": _env("HUBSPOT_CLIENT_SECRET"), "redirect_uri": _env("HUBSPOT_REDIRECT_URI"), "code": code}
        async with aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=10)) as session:
            async with session.post(url, data=data, allow_redirects=False) as response:
                token = await _json(response)
        if not token.get("access_token") or not token.get("refresh_token") or not token.get("expires_in"):
            raise ValueError("Invalid token response")
        credentials = {"access_token": token["access_token"], "refresh_token": token["refresh_token"],
                       "expires_at": str(int(time.time()) + int(token["expires_in"]))}
        generation = await set_secret(row["tenant_id"], row["connector_id"], json.dumps(credentials).encode(), expected_kind=provider, expected_shop=shop if provider == "shopify" else None)
        scopes = set(str(token.get("scope", "")).replace(",", " ").split())
        updated = await db_pool.fetch_one("""UPDATE connector_configs SET enabled = TRUE, health = 'degraded', health_checked_at = now(),
                                 has_full_history = %s WHERE tenant_id = %s AND id = %s AND kind = %s
                                 AND health_generation = %s RETURNING id""",
                              (provider == "shopify" and "read_all_orders" in scopes, row["tenant_id"], row["connector_id"], provider, generation))
        if not updated:
            raise ValueError("Connector changed during authorization")
    except Exception:
        raise HTTPException(status_code=400, detail="Provider connection failed") from None
    await mark_healthy(row["tenant_id"], row["connector_id"], expected_generation=generation)
    return RedirectResponse(get_dashboard_root() + "/dashboard/connectors?connected=" + provider, status_code=303)


@router.post("/shopify/uninstalled")
async def shopify_uninstalled(request: Request):
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 65536:
            raise HTTPException(status_code=413, detail="Webhook too large")
    body = bytes(raw)
    if request.headers.get("X-Shopify-Topic", "").lower() != "app/uninstalled" or not verify_webhook(body, request.headers.get("X-Shopify-Hmac-Sha256", ""), _env("SHOPIFY_CLIENT_SECRET")):
        raise HTTPException(status_code=401, detail="Invalid webhook")
    try:
        payload = json.loads(body)
        shop = validate_shop_domain(payload.get("myshopify_domain", ""))
        if validate_shop_domain(request.headers.get("X-Shopify-Shop-Domain", "")) != shop:
            raise ValueError("Shop mismatch")
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid webhook") from None
    await db_pool.execute("""UPDATE connector_configs SET health = 'unhealthy', health_checked_at = now(), health_generation = health_generation + 1
                             WHERE kind = 'shopify' AND config->>'shop' = %s""", (shop,))
    return {"ok": True}
