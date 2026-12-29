"""Copy the current dev-store token into the isolated Phase 41 connector."""
import asyncio
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import parse_qs, urlsplit

from dotenv import dotenv_values, load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def main():
    from connectors.commerce_clients import ShopifyReadClient

    source = dotenv_values(ROOT / ".env")
    evaluation = dotenv_values(ROOT / ".env.eval")
    urls = [urlsplit(source.get("POSTGRES_URI") or ""), urlsplit(evaluation.get("EVAL_DATABASE_URL") or "")]
    if (any(u.scheme not in {"postgres", "postgresql"} or not u.hostname or "," in u.netloc or
            set(k.lower() for k in parse_qs(u.query, keep_blank_values=True)) - {"sslmode", "channel_binding"}
            for u in urls) or urls[0].hostname.casefold() == urls[1].hostname.casefold() or
            any(os.environ.get(k) for k in ("PGHOST", "PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS"))):
        raise RuntimeError("A separate evaluation database is required")
    shop, token = source["LIVE_SHOPIFY_DEV_SHOP"], source["LIVE_SHOPIFY_DEV_TOKEN"]
    client = ShopifyReadClient(shop, token)
    await client.health()
    data = await client._query("query { currentAppInstallation { accessScopes { handle } } }", {})
    scopes = {item.get("handle") for item in (data.get("currentAppInstallation") or {}).get("accessScopes") or []}
    if "read_orders" not in scopes:
        raise RuntimeError("The token lacks read_orders")
    load_dotenv(ROOT / ".env", override=False)
    load_dotenv(ROOT / ".env.eval", override=True)
    os.environ.update(EVAL_MODE="1", EVAL_FIXTURE_SCHEMA="eval_phase40_20261229")
    from evals.eval_core.env import assert_eval_db_isolation
    assert_eval_db_isolation()
    from connectors.provider_health import health_check
    from connectors.vault_store import set_secret
    from tools import db_pool
    await db_pool.init_db_pool()
    try:
        rows = await db_pool.fetch_all("""SELECT c.id, c.tenant_id FROM connector_configs c
            JOIN tenants t ON c.tenant_id = t.id WHERE t.slug = %s AND c.name = %s
            AND c.kind = 'shopify' AND c.config->>'shop' = %s""",
            ("eval-phase41-live-store", "eval-shopify", shop))
        if len(rows) != 1:
            raise RuntimeError("Expected exactly one isolated development-store connector")
        row = rows[0]
        # No refresh credential is available; use a short evaluation-only lifetime.
        secret = json.dumps({"access_token": token, "expires_at": str(int(time.time()) + 3600)}).encode()
        generation = await set_secret(row["tenant_id"], row["id"], secret, expected_kind="shopify", expected_shop=shop)
        updated = await db_pool.fetch_one("""UPDATE connector_configs SET has_full_history = %s,
            health = 'degraded' WHERE tenant_id = %s AND id = %s AND health_generation = %s RETURNING id""",
            ("read_all_orders" in scopes, row["tenant_id"], row["id"], generation))
        if not updated:
            raise RuntimeError("Evaluation connector changed during update")
        await health_check(row["tenant_id"], row["id"])
        print(json.dumps({"eval_connectors_updated": 1, "health_check": "passed",
                          "read_all_orders": "read_all_orders" in scopes}))
    finally:
        await db_pool.close_db_pool()


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(main())
    except Exception as exc:
        print("Evaluation connector sync failed:", type(exc).__name__)
        raise SystemExit(1) from None
