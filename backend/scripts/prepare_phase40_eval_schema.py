"""Prepare a new schema on the separate eval database without copying tenant data."""
import argparse
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import parse_qs, unquote, urlsplit

from dotenv import dotenv_values
import psycopg


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--schema", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"eval_phase40_[a-z0-9_]+", args.schema):
        raise RuntimeError("Invalid fixture schema name")
    app = dotenv_values(".env").get("POSTGRES_URI") or ""
    target = dotenv_values(".env.eval").get("EVAL_DATABASE_URL") or ""
    a, b = urlsplit(app), urlsplit(target)
    for url in (a, b):
        if url.scheme not in {"postgres", "postgresql"} or not url.hostname or "," in url.netloc:
            raise RuntimeError("A direct database URL is required")
    if a.hostname.casefold() == b.hostname.casefold():
        raise RuntimeError("Eval database host must differ from application host")
    if any(os.environ.get(key) for key in ("PGHOST", "PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS")):
        raise RuntimeError("PostgreSQL environment overrides are not allowed")
    options = parse_qs(b.query, keep_blank_values=True)
    if set(options) - {"sslmode", "channel_binding"}:
        raise RuntimeError("Unsupported connection option")
    with psycopg.connect(target, connect_timeout=15) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regnamespace(%s) IS NOT NULL", (args.schema,))
            if cur.fetchone()[0]:
                raise RuntimeError("Fixture schema already exists")
            cur.execute("""SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'i')""")
            relation_names = {row[0] for row in cur.fetchall()}
            cur.execute("""SELECT DISTINCT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                WHERE n.nspname = 'public' AND NOT EXISTS (SELECT 1 FROM pg_depend d
                    WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e')""")
            function_names = {row[0] for row in cur.fetchall()}
    env = os.environ.copy()
    env.update(PGHOST=b.hostname, PGPORT=str(b.port or 5432), PGUSER=unquote(b.username or ""),
               PGPASSWORD=unquote(b.password or ""), PGDATABASE=unquote(b.path.lstrip("/")), PGCONNECT_TIMEOUT="15")
    if options.get("sslmode"):
        env["PGSSLMODE"] = options["sslmode"][0]
    if options.get("channel_binding"):
        env["PGCHANNELBINDING"] = options["channel_binding"][0]
    bin_dir = Path(r"C:\Program Files\PostgreSQL\18\bin")
    dump = subprocess.run([str(bin_dir / "pg_dump.exe"), "--schema-only", "--schema=public", "--no-owner", "--no-privileges"],
                          env=env, capture_output=True, text=True, timeout=120)
    if dump.returncode:
        raise RuntimeError("Could not inspect eval schema")
    script = dump.stdout
    for name in sorted(relation_names | function_names, key=len, reverse=True):
        quoted = '"' + name.replace('"', '""') + '"'
        script = script.replace(f"public.{quoted}", f'"{args.schema}".{quoted}')
        if re.fullmatch(r"[a-z_][a-z0-9_]*", name):
            script = re.sub(rf"\bpublic\.{re.escape(name)}\b", f'"{args.schema}".{name}', script)
    if re.search(r"\bCREATE SCHEMA public;", script):
        script = re.sub(r"\bCREATE SCHEMA public;", f'CREATE SCHEMA "{args.schema}";', script, count=1)
    else:
        script = f'CREATE SCHEMA "{args.schema}";\n' + script
    if re.search(r"\b(?:ALTER|DROP|CREATE)\s+(?:TABLE|VIEW|SEQUENCE|INDEX|FUNCTION|SCHEMA)\s+(?:IF\s+(?:NOT\s+)?EXISTS\s+)?public(?:\.|\s*;)", script, re.I):
        raise RuntimeError("Schema dump contains a public-schema mutation")
    if re.search(r"\bCREATE\s+EXTENSION\b[^;]*\bSCHEMA\s+public\b", script, re.I):
        raise RuntimeError("Schema dump contains a public extension mutation")
    root = Path(__file__).resolve().parents[1]
    script += f'\nSET search_path TO "{args.schema}", public;\n'
    for name in ("024_phase36_connectors.sql", "025_phase37_post_approvals.sql", "026_phase38_39_commerce_crm.sql", "027_phase40_41_grounding.sql"):
        script += (root / "migrations" / name).read_text(encoding="utf-8") + "\n"
    script += "INSERT INTO tenants (name, slug, config) VALUES ('Fixture Eval', 'eval-phase40-fixtures', '{}'::jsonb);\n"
    if not args.apply:
        print("Fixture schema preparation ready; no changes made.")
        print("Source relations:", len(relation_names), "non-extension functions:", len(function_names))
        return
    result = subprocess.run([str(bin_dir / "psql.exe"), "--no-psqlrc", "--single-transaction", "-v", "ON_ERROR_STOP=1", "-q"],
                            input=script, env=env, capture_output=True, text=True, timeout=180)
    if result.returncode:
        raise RuntimeError("Fixture schema preparation failed; transaction rolled back")
    print("Fixture schema created and migrations applied:", args.schema)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("Fixture schema preparation failed:", type(exc).__name__)
        raise SystemExit(1) from None
