"""Apply migration 027 only to an explicitly named schema on a separate eval host."""
import argparse
import os
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import psycopg
from psycopg import sql


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--schema", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"(?:test|eval)_[a-z0-9_]+", args.schema):
        raise SystemExit("Schema must start with test_ or eval_.")
    app = urlsplit(os.environ.get("POSTGRES_URI", ""))
    test = urlsplit(os.environ.get("EVAL_DATABASE_URL", ""))
    for url in (app, test):
        overrides = {k.lower() for k in parse_qs(url.query, keep_blank_values=True)}
        if url.scheme not in {"postgres", "postgresql"} or not url.hostname or "," in url.netloc or overrides & {"host", "hostaddr", "service", "options"}:
            raise SystemExit("A direct database URL is required for both targets.")
    if app.hostname.casefold() == test.hostname.casefold():
        raise SystemExit("Eval and application database hosts must differ.")
    if any(os.environ.get(key) for key in ("PGHOST", "PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS")):
        raise SystemExit("PostgreSQL connection overrides are not allowed.")
    migration = (Path(__file__).resolve().parents[1] / "migrations" / "027_phase40_41_grounding.sql").read_text(encoding="utf-8")
    with psycopg.connect(os.environ["EVAL_DATABASE_URL"], connect_timeout=15) as conn:
        with conn.transaction():
            conn.execute(sql.SQL("SET LOCAL search_path TO {} ").format(sql.Identifier(args.schema)))
            for table in ("tenants", "tickets", "proposals"):
                row = conn.execute("SELECT to_regclass(%s) AS name", (f"{args.schema}.{table}",)).fetchone()
                if not row[0]:
                    raise RuntimeError("Required table is missing from the test schema")
            conn.execute(migration, prepare=False)
    print(f"Migration 027 applied to test schema {args.schema}.")


if __name__ == "__main__":
    main()
