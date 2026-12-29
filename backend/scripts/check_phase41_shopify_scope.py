"""Inspect only Shopify development-store order access scopes."""
import asyncio
import argparse
import json
import os
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sync-isolated-eval", action="store_true")
    args = parser.parse_args()
    from connectors.commerce_clients import ShopifyReadClient
    env = dotenv_values(ROOT / ".env")
    client = ShopifyReadClient(env["LIVE_SHOPIFY_DEV_SHOP"], env["LIVE_SHOPIFY_DEV_TOKEN"])
    result = await client._query("query { currentAppInstallation { accessScopes { handle } } }", {})
    scopes = {row.get("handle") for row in (result.get("currentAppInstallation") or {}).get("accessScopes") or []}
    full_history = "read_all_orders" in scopes
    result = {"read_orders": "read_orders" in scopes, "read_all_orders": full_history}
    if args.sync_isolated_eval:
        import psycopg
        evaluation = dotenv_values(ROOT / ".env.eval")
        app_url = urlsplit(env.get("POSTGRES_URI") or "")
        eval_url = urlsplit(evaluation.get("EVAL_DATABASE_URL") or "")
        if (any(u.scheme not in {"postgres", "postgresql"} or not u.hostname or "," in u.netloc or
                set(k.lower() for k in parse_qs(u.query, keep_blank_values=True)) - {"sslmode", "channel_binding"}
                for u in (app_url, eval_url)) or app_url.hostname.casefold() == eval_url.hostname.casefold() or
                any(os.environ.get(k) for k in ("PGHOST", "PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS"))):
            raise RuntimeError("An isolated eval database is required")
        with psycopg.connect(evaluation["EVAL_DATABASE_URL"], connect_timeout=15) as conn:
            rows = conn.execute("""UPDATE eval_phase40_20261229.connector_configs c SET has_full_history = %s
                FROM eval_phase40_20261229.tenants t WHERE c.tenant_id = t.id AND t.slug = 'eval-phase41-live-store'
                AND c.kind = 'shopify' AND c.name = 'eval-shopify' AND c.config->>'shop' = %s RETURNING c.id""",
                (full_history, env["LIVE_SHOPIFY_DEV_SHOP"])).fetchall()
            if len(rows) != 1:
                raise RuntimeError("Expected exactly one isolated evaluation connector")
        result["isolated_eval_connectors_updated"] = len(rows)
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print("Scope check failed:", type(exc).__name__)
        raise SystemExit(1) from None
