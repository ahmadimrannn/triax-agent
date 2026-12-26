from pathlib import Path
from uuid import uuid4

from psycopg import sql

import pytest

from tools import db_pool


# Paths to the migration and its down script.
UP_PATH = Path(__file__).resolve().parents[1] / "migrations" / "019_phase30_intents.sql"
DOWN_PATH = Path(__file__).resolve().parents[1] / "migrations" / "down" / "019_phase30_intents_down.sql"


# Run a query inside one transaction and roll back afterwards.
async def _column_names(conn, table):
    # Query column names.
    cur = await conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = %s",
        (table,),
    )
    # Return a plain set.
    return {row["column_name"] for row in await cur.fetchall()}


# Migration goes up and down cleanly in one rolled back transaction.
@pytest.mark.asyncio
async def test_migration_up_and_down():
    # Migration files must exist.
    assert UP_PATH.exists()
    # Down file must exist.
    assert DOWN_PATH.exists()
    # Start a DB pool.
    await db_pool.init_db_pool()
    try:
        # Read migration SQL.
        up_sql = UP_PATH.read_text(encoding="utf-8")
        # Read down SQL.
        down_sql = DOWN_PATH.read_text(encoding="utf-8")
        # Forced rollback sentinel.
        class _Rollback(Exception):
            pass
        # Open one connection.
        async with db_pool.pool.connection() as conn:
            # Force rollback at the end.
            try:
                async with conn.transaction():
                    # Use a transaction-local isolated pre-Phase-30 schema, not the later public views.
                    schema = sql.Identifier(f"phase30_test_{uuid4().hex}")
                    await conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
                    await conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(schema))
                    await conn.execute("CREATE TABLE tenants (id UUID PRIMARY KEY, config JSONB NOT NULL DEFAULT '{}'::jsonb)")
                    await conn.execute("CREATE TABLE ticket_issues (id UUID PRIMARY KEY)")
                    await conn.execute("CREATE TABLE proposals (id UUID PRIMARY KEY)")
                    # Apply up migration with simple query mode for multiple statements.
                    await conn.execute(up_sql, prepare=False)
                    # Check new issue columns.
                    issue_cols = await _column_names(conn, "ticket_issues")
                    # All new issue columns exist.
                    assert {"intent", "smalltalk_kind", "source_text", "intent_overridden", "override_reason"}.issubset(issue_cols)
                    # Check reviewer note column.
                    proposal_cols = await _column_names(conn, "proposals")
                    # Reviewer note exists.
                    assert "reviewer_note" in proposal_cols
                    # Check template table.
                    template_cols = await _column_names(conn, "tenant_templates")
                    # Template columns exist.
                    assert {"tenant_id", "kind", "language", "text"}.issubset(template_cols)
                    # Apply down migration with simple query mode for multiple statements.
                    await conn.execute(down_sql, prepare=False)
                    # New issue columns are gone.
                    issue_cols_down = await _column_names(conn, "ticket_issues")
                    # Verify removal.
                    assert "intent" not in issue_cols_down
                    # Reviewer note is gone.
                    proposal_cols_down = await _column_names(conn, "proposals")
                    # Verify removal.
                    assert "reviewer_note" not in proposal_cols_down
                    # Template table is gone.
                    cur = await conn.execute("SELECT to_regclass('tenant_templates') AS name")
                    # Read the row.
                    row = await cur.fetchone()
                    # Table must not exist.
                    assert row["name"] is None
                    # Roll back all changes.
                    raise _Rollback()
            except _Rollback:
                # Expected rollback path.
                pass
    finally:
        # Close the pool.
        await db_pool.close_db_pool()
