"""Apply and check migration 022 on the configured isolated eval database."""

from pathlib import Path

import psycopg

from safe_test_database import configure_test_environment
import os


def main():
    host = configure_test_environment()
    print(f"Isolated eval database host: {host}; EVAL_MODE unset", flush=True)
    path = Path(__file__).resolve().parents[1] / "migrations" / "022_phase34_message_language.sql"
    migration = path.read_text(encoding="utf-8")
    with psycopg.connect(os.environ["POSTGRES_URI"]) as conn:
        database = conn.execute("SELECT current_database()").fetchone()[0]
        before = conn.execute("SELECT count(*) FROM conversation_messages").fetchone()[0]
        existing = conn.execute("""SELECT count(*) FROM information_schema.columns
            WHERE table_schema = current_schema() AND table_name = 'conversation_messages'
            AND column_name IN ('detected_language', 'language_confident')""").fetchone()[0]
        conn.execute(migration, prepare=False)
        conn.execute(migration, prepare=False)
        columns = conn.execute("""SELECT column_name, is_nullable, column_default FROM information_schema.columns
            WHERE table_schema = current_schema() AND table_name = 'conversation_messages'
            AND column_name IN ('detected_language', 'language_confident') ORDER BY column_name""").fetchall()
        after = conn.execute("SELECT count(*) FROM conversation_messages").fetchone()[0]
        null_defaults = conn.execute("""SELECT count(*) FROM conversation_messages
            WHERE detected_language IS NULL AND language_confident = FALSE""").fetchone()[0]
        if len(columns) != 2 or before != after or (existing == 0 and null_defaults != before):
            raise RuntimeError("Migration verification failed; rolling back")
        print(f"Database: {database}; rows before: {before}; rows after: {after}")
        print(f"Existing columns before migration: {existing}; safe-default rows after: {null_defaults}")
        print(f"Columns: {columns}; migration applied twice successfully")


if __name__ == "__main__":
    main()
