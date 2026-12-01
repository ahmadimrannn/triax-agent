import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

load_dotenv()


def run_migrations() -> None:
    uri = os.getenv("POSTGRES_URI")
    if not uri:
        raise RuntimeError("POSTGRES_URI is not configured")

    migrations_dir = Path(__file__).resolve().parents[2] / "migrations"
    sql_files = sorted(migrations_dir.glob("*.sql"))

    with psycopg.connect(uri, autocommit=True) as conn:
        for sql_file in sql_files:
            print(f"Applying migration: {sql_file.name}")
            conn.execute(sql_file.read_text(encoding="utf-8"))
            print(f"Applied: {sql_file.name}")


if __name__ == "__main__":
    run_migrations()
