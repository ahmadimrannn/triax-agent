"""Apply the conversation and language migrations to the application database."""

import os
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from dotenv import dotenv_values


def main():
    """Apply both migrations together and verify the new schema."""
    root = Path(__file__).resolve().parents[1]
    app_url = dotenv_values(root / ".env").get("POSTGRES_URI")
    eval_url = dotenv_values(root / ".env.eval").get("EVAL_DATABASE_URL")
    if any(os.environ.get(key) for key in ("PGHOST", "PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS")):
        raise RuntimeError("Database environment overrides are not allowed")
    if not app_url or not eval_url or not urlsplit(app_url).hostname or not urlsplit(eval_url).hostname:
        raise RuntimeError("Application and isolated database URLs are required")
    if urlsplit(app_url).hostname.casefold() == urlsplit(eval_url).hostname.casefold():
        raise RuntimeError("Application and isolated database hosts must differ")
    with psycopg.connect(app_url, connect_timeout=15) as conn:
        conn.execute("SET LOCAL lock_timeout = '10s'")
        conn.execute("SET LOCAL statement_timeout = '120s'")
        if conn.execute("SELECT current_schema()").fetchone()[0] != "public":
            raise RuntimeError("Expected the application public schema")
        if conn.execute("SELECT to_regclass('public.conversation_turns')").fetchone()[0]:
            raise RuntimeError("Conversation schema already exists; inspect before applying")
        before = conn.execute("SELECT count(*) FROM tickets").fetchone()[0]
        eligible = conn.execute("SELECT count(*) FROM tickets WHERE status NOT IN ('ignored', 'ignored_spam')").fetchone()[0]
        for name in ("021_phase33_conversations.sql", "022_phase34_message_language.sql"):
            conn.execute((root / "migrations" / name).read_text(encoding="utf-8"), prepare=False)
        after = conn.execute("SELECT count(*) FROM tickets").fetchone()[0]
        turns = conn.execute("SELECT count(*) FROM conversation_turns").fetchone()[0]
        messages = conn.execute("SELECT count(*) FROM conversation_messages").fetchone()[0]
        views = conn.execute("""SELECT count(*) FROM information_schema.views WHERE table_schema = 'public'
            AND table_name = ANY(%s)""", (["active_ticket_claims", "active_ticket_issues", "active_ticket_proposals", "active_ticket_issue_decisions"],)).fetchone()[0]
        columns = conn.execute("""SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public'
            AND table_name = 'conversation_messages' AND column_name = ANY(%s)""", (["detected_language", "language_confident"],)).fetchone()[0]
        identity_fk = conn.execute("SELECT count(*) FROM pg_constraint WHERE conrelid = 'tickets'::regclass AND conname = 'tickets_customer_tenant_fk'").fetchone()[0]
        if before != after or turns != eligible or views != 4 or columns != 2 or identity_fk != 1:
            raise RuntimeError("Migration verification failed; transaction rolled back")
        print(f"Verified in transaction: tickets {before} before and {after} after; eligible {eligible}; turns {turns}; messages {messages}; active views {views}/4; language columns {columns}/2; identity foreign key {identity_fk}/1")
    print("Migrations 021 and 022 committed")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Migration failed ({type(exc).__name__}); no successful commit reported")
        raise SystemExit(1) from None
