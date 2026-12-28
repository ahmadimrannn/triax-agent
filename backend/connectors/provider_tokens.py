"""Read and refresh OAuth credentials under a cross-worker transaction lock."""
import json
import os
import time
import aiohttp
from connectors.commerce_clients import _json, validate_shop_domain
from connectors.vault import decrypt_secret, encrypt_secret, unwrap_tenant_key
from tools import db_pool


class ProviderAuthError(Exception):
    pass


async def access_token(tenant_id, connector_id, provider: str) -> str:
    generation = None
    try:
        async with db_pool.get_db_connection() as conn:
            async with conn.transaction():
                async with conn.cursor() as cur:
                    await cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"provider-refresh:{tenant_id}:{connector_id}",))
                    await cur.execute("""SELECT c.config, c.encrypted_secret, c.health_generation, k.encrypted_key FROM connector_configs c
                        JOIN connector_tenant_keys k ON k.tenant_id = c.tenant_id
                        WHERE c.tenant_id = %s AND c.id = %s AND c.kind = %s AND c.enabled FOR UPDATE OF c""",
                        (tenant_id, connector_id, provider))
                    row = await cur.fetchone()
                    if not row or not row["encrypted_secret"]:
                        raise ProviderAuthError("Credential unavailable")
                    generation = row["health_generation"]
                    key = unwrap_tenant_key(tenant_id, row["encrypted_key"])
                    creds = json.loads(decrypt_secret(tenant_id, connector_id, key, row["encrypted_secret"]))
                    if int(creds.get("expires_at", "0")) > int(time.time()) + 60:
                        return creds["access_token"]
                    if provider == "shopify":
                        shop = validate_shop_domain(row["config"]["shop"])
                        url = f"https://{shop}/admin/oauth/access_token"
                        data = {"grant_type": "refresh_token", "refresh_token": creds["refresh_token"],
                                "client_id": os.environ["SHOPIFY_CLIENT_ID"], "client_secret": os.environ["SHOPIFY_CLIENT_SECRET"]}
                    elif provider == "hubspot":
                        url = "https://api.hubapi.com/oauth/v1/token"
                        data = {"grant_type": "refresh_token", "refresh_token": creds["refresh_token"],
                                "client_id": os.environ["HUBSPOT_CLIENT_ID"], "client_secret": os.environ["HUBSPOT_CLIENT_SECRET"]}
                    else:
                        raise ProviderAuthError("Invalid provider")
                    async with aiohttp.ClientSession(trust_env=False, timeout=aiohttp.ClientTimeout(total=8)) as session:
                        async with session.post(url, data=data, allow_redirects=False) as response:
                            if response.status in {400, 401, 403}:
                                raise ProviderAuthError("Provider authorization failed")
                            token = await _json(response)
                    if not token.get("access_token") or not token.get("expires_in"):
                        raise ProviderAuthError("Invalid token response")
                    creds = {"access_token": token["access_token"], "refresh_token": token.get("refresh_token") or creds["refresh_token"],
                             "expires_at": str(int(time.time()) + int(token["expires_in"]))}
                    encrypted = encrypt_secret(tenant_id, connector_id, key, json.dumps(creds).encode())
                    await cur.execute("UPDATE connector_configs SET encrypted_secret = %s WHERE tenant_id = %s AND id = %s", (encrypted, tenant_id, connector_id))
                    return creds["access_token"]
    except ProviderAuthError:
        if generation is not None:
            await db_pool.execute("UPDATE connector_configs SET health = 'unhealthy', health_checked_at = now() WHERE tenant_id = %s AND id = %s AND health_generation = %s", (tenant_id, connector_id, generation))
        raise


async def restricted_stripe_key(tenant_id, connector_id) -> str:
    row = await db_pool.fetch_one("""SELECT c.encrypted_secret, k.encrypted_key FROM connector_configs c
        JOIN connector_tenant_keys k ON k.tenant_id = c.tenant_id
        WHERE c.tenant_id = %s AND c.id = %s AND c.kind = 'stripe' AND c.enabled""", (tenant_id, connector_id))
    if not row or not row["encrypted_secret"]:
        raise ProviderAuthError("Credential unavailable")
    key = unwrap_tenant_key(tenant_id, row["encrypted_key"])
    credentials = json.loads(decrypt_secret(tenant_id, connector_id, key, row["encrypted_secret"]))
    result = credentials.get("restricted_key", "")
    if not result.startswith("rk_"):
        raise ProviderAuthError("Invalid restricted key")
    return result


async def ship24_api_key(tenant_id, connector_id) -> str:
    row = await db_pool.fetch_one("""SELECT c.encrypted_secret, k.encrypted_key FROM connector_configs c
        JOIN connector_tenant_keys k ON k.tenant_id = c.tenant_id
        WHERE c.tenant_id = %s AND c.id = %s AND c.kind = 'ship24' AND c.enabled""", (tenant_id, connector_id))
    if not row or not row["encrypted_secret"]:
        raise ProviderAuthError("Credential unavailable")
    key = unwrap_tenant_key(tenant_id, row["encrypted_key"])
    credentials = json.loads(decrypt_secret(tenant_id, connector_id, key, row["encrypted_secret"]))
    result = credentials.get("api_key", "")
    if not result:
        raise ProviderAuthError("Tracking key unavailable")
    return result
