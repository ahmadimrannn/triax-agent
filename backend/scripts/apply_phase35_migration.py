"""Apply migration 023 to the configured application database."""

import argparse
import os
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from dotenv import dotenv_values


def main():
    """Check the target and apply the migration in one transaction."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    app_url = dotenv_values(root / ".env").get("POSTGRES_URI")
    eval_url = dotenv_values(root / ".env.eval").get("EVAL_DATABASE_URL")
    if any(os.environ.get(key) for key in ("PGHOST", "PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS")):
        raise RuntimeError("PostgreSQL environment overrides are not allowed")
    if not app_url or not eval_url or not urlsplit(app_url).hostname or not urlsplit(eval_url).hostname:
        raise RuntimeError("Application and isolated test database URLs must be configured")
    if urlsplit(app_url).hostname.casefold() == urlsplit(eval_url).hostname.casefold():
        raise RuntimeError("Application and test database hosts must differ")
    migration = (root / "migrations" / "023_phase35_customer_identity.sql").read_text(encoding="utf-8")
    with psycopg.connect(app_url, connect_timeout=15) as conn:
        conn.execute("SET LOCAL lock_timeout = '10s'")
        conn.execute("SET LOCAL statement_timeout = '120s'")
        schema = conn.execute("SELECT current_schema()").fetchone()[0]
        if schema != "public":
            raise RuntimeError("Expected the application public schema")
        names = ("customers", "customer_identifiers", "customer_merges")
        tables = conn.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = ANY(%s)", (list(names),)).fetchone()[0]
        columns = conn.execute("""SELECT count(*) FROM information_schema.columns WHERE table_schema = current_schema()
            AND table_name = 'tickets' AND column_name = ANY(%s)""", (["customer_id", "identity_level", "identity_source", "identity_reason"],)).fetchone()[0]
        before = conn.execute("SELECT count(*) FROM tickets").fetchone()[0]
        print(f"Application schema: {schema}; existing Phase 35 tables: {tables}/3; ticket columns: {columns}/4; existing tickets: {before}")
        if (tables, columns) not in {(0, 0), (3, 4)}:
            raise RuntimeError("Partial Phase 35 schema exists; inspect it before applying")
        if not args.apply:
            print("Preflight complete; migration not applied")
            return
        conn.execute(migration, prepare=False)
        after = conn.execute("SELECT count(*) FROM tickets").fetchone()[0]
        present = conn.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = ANY(%s)", (list(names),)).fetchone()[0]
        added = conn.execute("""SELECT count(*) FROM information_schema.columns WHERE table_schema = current_schema()
            AND table_name = 'tickets' AND column_name = ANY(%s)""", (["customer_id", "identity_level", "identity_source", "identity_reason"],)).fetchone()[0]
        safe = conn.execute("SELECT count(*) FROM tickets WHERE customer_id IS NULL AND identity_level = 'unverified'").fetchone()[0]
        fk = conn.execute("SELECT count(*) FROM pg_constraint WHERE conrelid = 'tickets'::regclass AND conname = 'tickets_customer_tenant_fk' AND contype = 'f'").fetchone()[0]
        if present != 3 or added != 4 or fk != 1 or before != after or (columns == 0 and safe != before):
            raise RuntimeError("Migration verification failed; transaction rolled back")
        print(f"Verified in transaction: tables {present}/3; ticket columns {added}/4; tenant foreign keys {fk}/1; tickets before {before}, after {after}; unlinked unverified tickets {safe}")
    print("Migration committed")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Migration failed ({type(exc).__name__}); no successful commit reported")
        raise SystemExit(1) from None
