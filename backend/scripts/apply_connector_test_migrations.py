"""Apply connector migrations only to a separately configured test database."""

import argparse
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import psycopg
from dotenv import dotenv_values


def main():
    """Refuse ambiguous targets and apply migrations twice in one transaction."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    app_url = dotenv_values(root / ".env").get("POSTGRES_URI")
    test_url = dotenv_values(root / ".env.eval").get("EVAL_DATABASE_URL")
    if any(os.environ.get(key) for key in ("PGHOST", "PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS")):
        raise RuntimeError("PostgreSQL environment overrides are not allowed")
    app, test = urlsplit(app_url or ""), urlsplit(test_url or "")
    if not app.hostname or not test.hostname or app.hostname.casefold() == test.hostname.casefold():
        raise RuntimeError("A separate test database host is required")
    if any(part.scheme not in {"postgres", "postgresql"} or "," in part.netloc or
           any(key.lower() in {"host", "hostaddr", "service", "options"} for key in parse_qs(part.query, keep_blank_values=True))
           for part in (app, test)):
        raise RuntimeError("Database URL contains an unsafe connection override")
    if not args.apply:
        print("Test target checks passed; no migration applied")
        return
    migrations = [(root / "migrations" / name).read_text(encoding="utf-8") for name in
                  ("024_phase36_connectors.sql", "025_phase37_post_approvals.sql")]
    with psycopg.connect(test_url, connect_timeout=15) as conn:
        conn.execute("SET LOCAL lock_timeout = '10s'")
        conn.execute("SET LOCAL statement_timeout = '120s'")
        for migration in migrations:
            conn.execute(migration, prepare=False)
            conn.execute(migration, prepare=False)
    print("Test migration applied twice successfully")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Test migration failed ({type(exc).__name__}); transaction rolled back")
        raise SystemExit(1) from None
