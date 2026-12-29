"""Rehearse or apply missing Phase 36 through 41 migrations on one named database."""
import argparse
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from dotenv import dotenv_values
import psycopg

ROOT = Path(__file__).resolve().parents[1]
FILES = {
    24: "024_phase36_connectors.sql", 25: "025_phase37_post_approvals.sql",
    26: "026_phase38_39_commerce_crm.sql", 27: "027_phase40_41_grounding.sql",
}
TABLES = {24: {"connector_tenant_keys", "connector_configs", "connector_call_audit", "connector_runtime_state"},
          25: {"connector_post_approvals"}, 26: {"crm_writebacks", "crm_vip_cache", "tracking_cache"}}
COLUMNS = {
    26: {("connector_configs", "health"), ("connector_configs", "health_checked_at"),
         ("connector_configs", "health_generation"), ("connector_configs", "has_full_history"),
         ("tickets", "order_snapshot"), ("tickets", "crm_context"), ("tickets", "connector_hold_reason"),
         ("tickets", "connector_hold_id"), ("tickets", "connector_recovery_attempts"),
         ("tickets", "connector_recovery_window_started"), ("oauth_states", "connector_id"), ("oauth_states", "context")},
    27: {(name, column) for name, columns in {"tickets": ("tool_facts", "tool_facts_turn_id", "tool_facts_turn_revision",
        "needs_human_decision", "human_decision_reason", "gate_reasons"), "proposals": ("tool_citations", "category_autonomy",
        "shadow_category", "shadow_compared_at")}.items() for column in columns},
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("eval", "app"), required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if any(os.environ.get(key) for key in ("PGHOST", "PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS")):
        raise RuntimeError("PostgreSQL environment overrides are not allowed")
    urls = {"app": dotenv_values(ROOT / ".env").get("POSTGRES_URI") or "",
            "eval": dotenv_values(ROOT / ".env.eval").get("EVAL_DATABASE_URL") or ""}
    parsed = {name: urlsplit(url) for name, url in urls.items()}
    for url in parsed.values():
        if (url.scheme not in {"postgres", "postgresql"} or not url.hostname or "," in url.netloc or
                set(k.lower() for k in parse_qs(url.query, keep_blank_values=True)) - {"sslmode", "channel_binding"}):
            raise RuntimeError("A direct database URL with approved options is required")
    if parsed["app"].hostname.casefold() == parsed["eval"].hostname.casefold():
        raise RuntimeError("Application and evaluation hosts must differ")
    with psycopg.connect(urls[args.target], connect_timeout=15) as conn:
        conn.execute("SET LOCAL search_path TO public")
        conn.execute("SET LOCAL lock_timeout = '10s'")
        conn.execute("SET LOCAL statement_timeout = '120s'")
        if conn.execute("SELECT current_schema()").fetchone()[0] != "public":
            raise RuntimeError("Expected the public schema")
        existing_tables = {row[0] for row in conn.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public'").fetchall()}
        existing_columns = set(conn.execute("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema='public'").fetchall())
        required = {"tenants", "tickets", "proposals", "customers", "customer_identifiers", "oauth_states"}
        if not required <= existing_tables:
            raise RuntimeError("Required earlier migration objects are missing")
        if conn.execute("SELECT count(*) FROM tenants WHERE config IS NOT NULL AND jsonb_typeof(config) <> 'object'").fetchone()[0]:
            raise RuntimeError("Tenant configuration contains a non-object value")
        counts_before = tuple(conn.execute(f"SELECT count(*) FROM public.{name}").fetchone()[0] for name in ("tenants", "tickets", "proposals"))
        missing_config = conn.execute("""SELECT count(*) FROM tenants WHERE NOT (coalesce(config, '{}'::jsonb) ?&
            ARRAY['intent_connector_map', 'category_autonomy', 'late_after_days']) OR
            (jsonb_typeof(config->'categories') = 'array' AND NOT (config->'categories' ? 'order_status'))""").fetchone()[0]
        needed = [number for number in FILES if (TABLES.get(number, set()) - existing_tables or
                  COLUMNS.get(number, set()) - existing_columns or (number == 27 and missing_config))]
        print(f"{args.target}: before tenants/tickets/proposals={counts_before}; missing tenant configs={missing_config}; migrations={needed}", flush=True)
        for number in needed:
            conn.execute((ROOT / "migrations" / FILES[number]).read_text(encoding="utf-8"), prepare=False)
        tables_after = {row[0] for row in conn.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public'").fetchall()}
        columns_after = set(conn.execute("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema='public'").fetchall())
        counts_after = tuple(conn.execute(f"SELECT count(*) FROM public.{name}").fetchone()[0] for name in ("tenants", "tickets", "proposals"))
        config_after = conn.execute("""SELECT count(*) FROM tenants WHERE NOT (coalesce(config, '{}'::jsonb) ?&
            ARRAY['intent_connector_map', 'category_autonomy', 'late_after_days']) OR
            (jsonb_typeof(config->'categories') = 'array' AND NOT (config->'categories' ? 'order_status'))""").fetchone()[0]
        if counts_before != counts_after or config_after or any(v - tables_after for v in TABLES.values()) or any(v - columns_after for v in COLUMNS.values()):
            raise RuntimeError("Migration verification failed; transaction will roll back")
        if args.apply:
            conn.commit()
            print(f"{args.target}: committed; counts preserved; tenant configs complete", flush=True)
        else:
            conn.rollback()
            print(f"{args.target}: rehearsal rolled back; counts preserved; tenant configs complete", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Migration failed ({type(exc).__name__}); no successful commit reported", flush=True)
        raise SystemExit(1) from None
