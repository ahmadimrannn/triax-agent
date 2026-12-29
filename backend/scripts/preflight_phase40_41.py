"""Print non-secret eval database and sandbox readiness information."""
from urllib.parse import parse_qs, urlsplit

from dotenv import dotenv_values
import psycopg


def main():
    app = dotenv_values(".env")
    evaluation = dotenv_values(".env.eval")
    urls = [urlsplit(app.get("POSTGRES_URI") or ""), urlsplit(evaluation.get("EVAL_DATABASE_URL") or "")]
    for url in urls:
        if url.scheme not in {"postgres", "postgresql"} or not url.hostname or "," in url.netloc or {
            k.lower() for k in parse_qs(url.query, keep_blank_values=True)
        } & {"host", "hostaddr", "service", "options"}:
            raise RuntimeError("Invalid or ambiguous database target")
    if urls[0].hostname.casefold() == urls[1].hostname.casefold():
        raise RuntimeError("Eval database is not on a separate host")
    print("Eval connection option names:", sorted(parse_qs(urls[1].query, keep_blank_values=True)))
    with psycopg.connect(evaluation["EVAL_DATABASE_URL"], connect_timeout=15) as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT table_schema, count(*) FROM information_schema.tables
                WHERE table_name IN ('tenants', 'tickets', 'proposals')
                AND table_schema NOT IN ('pg_catalog', 'information_schema') GROUP BY table_schema ORDER BY table_schema""")
            print("Schemas and required table counts:", cur.fetchall())
            cur.execute("""SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                AND table_name = 'tickets' AND column_name = 'tool_facts')""")
            print("Eval public has phase 40 columns:", cur.fetchone()[0])
            cur.execute("SELECT count(*) FROM public.tenants WHERE slug LIKE 'eval-%'")
            print("Eval tenant count:", cur.fetchone()[0])
            cur.execute("""SELECT count(*) FILTER (WHERE table_type = 'BASE TABLE'),
                count(*) FILTER (WHERE table_type = 'VIEW') FROM information_schema.tables WHERE table_schema = 'public'""")
            print("Eval public tables and views:", cur.fetchone())
            cur.execute("SHOW server_version_num")
            print("Eval PostgreSQL version number:", cur.fetchone()[0])
            for table in ("customers", "customer_identifiers", "connector_configs", "crm_vip_cache", "tracking_cache", "conversation_turns"):
                cur.execute("SELECT to_regclass(%s) IS NOT NULL", (f"public.{table}",))
                print(f"Eval table {table}:", cur.fetchone()[0])
    print("Stripe key is test restricted:", (app.get("LIVE_STRIPE_TEST_RESTRICTED_KEY") or "").startswith("rk_test_"))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Preflight failed:", type(exc).__name__)
        text = str(exc).lower()
        for label, terms in {
            "timeout": ("timed out", "timeout"), "connection_refused": ("connection refused",),
            "dns": ("name or service not known", "getaddrinfo", "could not translate host"),
            "authentication": ("authentication failed", "password authentication"),
            "connection_limit": ("too many connections",), "ssl": ("ssl", "tls"),
            "server_unavailable": ("unavailable", "could not connect", "connection is closed"),
        }.items():
            if any(term in text for term in terms):
                print("Failure category:", label)
        raise SystemExit(1) from None
