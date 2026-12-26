"""Check migration 022 in a disposable schema on the isolated test database."""

import os
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from scripts.safe_test_database import assert_current_test_database


def test_migration_022_preserves_existing_rows_and_is_idempotent():
    assert_current_test_database()
    migration = (Path(__file__).resolve().parents[1] / "migrations" / "022_phase34_message_language.sql").read_text(encoding="utf-8")
    schema = sql.Identifier(f"phase34_{uuid4().hex}")
    with psycopg.connect(os.environ["POSTGRES_URI"]) as conn:
        with conn.transaction(force_rollback=True):
            conn.execute(sql.SQL("CREATE SCHEMA {} ").format(schema))
            conn.execute(sql.SQL("SET LOCAL search_path TO {} ").format(schema))
            conn.execute("CREATE TABLE conversation_messages (id integer PRIMARY KEY)")
            conn.execute("INSERT INTO conversation_messages (id) VALUES (1)")
            conn.execute(migration, prepare=False)
            conn.execute(migration, prepare=False)
            assert conn.execute("SELECT detected_language, language_confident FROM conversation_messages WHERE id = 1").fetchone() == (None, False)
            conn.execute("UPDATE conversation_messages SET detected_language = 'ur', language_confident = TRUE WHERE id = 1")
            assert conn.execute("SELECT detected_language, language_confident FROM conversation_messages WHERE id = 1").fetchone() == ("ur", True)
            with conn.transaction(force_rollback=True):
                try:
                    conn.execute("UPDATE conversation_messages SET detected_language = 'invalid' WHERE id = 1")
                except psycopg.errors.CheckViolation:
                    pass
                else:
                    raise AssertionError("invalid language accepted")
