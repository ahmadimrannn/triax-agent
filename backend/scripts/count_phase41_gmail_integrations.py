"""Count active integrations for the owner's specified Gmail test inbox."""
import json
import os
from pathlib import Path

from dotenv import dotenv_values
import psycopg


def main():
    inbox = os.getenv("TRIAX_PHASE41_TEST_INBOX", "").strip().lower()
    if not inbox:
        raise RuntimeError("A test inbox is required")
    env = dotenv_values(Path(__file__).resolve().parents[1] / ".env")
    with psycopg.connect(env["POSTGRES_URI"], connect_timeout=15) as conn:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            row = conn.execute("""SELECT count(*) FILTER (WHERE tenant_id = %s) AS configured_tenant,
                count(*) FILTER (WHERE tenant_id <> %s) AS other_tenants FROM integrations
                WHERE provider = 'gmail' AND status = 'active' AND lower(external_account_id) = %s""",
                (env["TENANT_ID"], env["TENANT_ID"], inbox)).fetchone()
    print(json.dumps({"configured_tenant": row[0], "other_tenants": row[1]}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Integration count failed:", type(exc).__name__)
        raise SystemExit(1) from None
