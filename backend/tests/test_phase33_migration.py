"""Exercise the migration against populated PostgreSQL tables in a disposable schema."""

import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row


MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


@pytest.fixture
def phase33_db():
    dsn = os.getenv("PHASE33_TEST_POSTGRES_URI")
    if not dsn:
        pytest.skip("requires PHASE33_TEST_POSTGRES_URI for disposable PostgreSQL tests")
    params = conninfo_to_dict(dsn)
    assert params.get("host") in {"127.0.0.1", "localhost", "::1"}
    assert not params.get("hostaddr")
    schema = sql.Identifier(f"phase33_{uuid4().hex}")
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(schema))
        yield conn
        conn.rollback()


def make_phase32_schema(conn):
    conn.execute("""
        CREATE TABLE tenants (id UUID PRIMARY KEY DEFAULT gen_random_uuid(), name TEXT DEFAULT 'Test',
                              slug TEXT DEFAULT 'test', status TEXT DEFAULT 'active',
                              created_at TIMESTAMPTZ DEFAULT now(), config JSONB DEFAULT '{}'::jsonb);
        CREATE TABLE tickets (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id UUID NOT NULL REFERENCES tenants(id),
            body TEXT, status TEXT, source TEXT, external_id TEXT, thread_id TEXT, thread_ref TEXT,
            category TEXT, urgency TEXT, source_integration_id UUID, source_resource_id UUID,
            external_ticket_id TEXT, external_thread_id TEXT,
            source_meta JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE TABLE ticket_issues (id UUID DEFAULT gen_random_uuid(), ticket_id UUID REFERENCES tickets(id),
                                    category TEXT, urgency TEXT, summary TEXT, created_at TIMESTAMPTZ DEFAULT now());
        CREATE TABLE proposals (proposal_id UUID DEFAULT gen_random_uuid(),
                                ticket_id UUID REFERENCES tickets(id), tenant_id UUID, issue_id TEXT, status TEXT,
                                category TEXT, urgency TEXT, draft_text TEXT, citations JSONB, grounding_status TEXT,
                                uncovered_aspects JSONB, would_auto_send BOOLEAN, created_at TIMESTAMPTZ DEFAULT now(),
                                updated_at TIMESTAMPTZ DEFAULT now(), decided_by TEXT, decided_at TIMESTAMPTZ,
                                decision_note TEXT,
                                UNIQUE (ticket_id, issue_id));
    """)
    for name in (
        "002_phase11_outbound_log.sql",
        "005_phase17_token_usage.sql",
        "016_per_issue_decisions_and_ticket_fields.sql",
        "020_phase32_inbound_safety.sql",
        "019_phase30_intents.sql",
    ):
        conn.execute((MIGRATIONS / name).read_text(encoding="utf8"), prepare=False)


def test_migration_backfills_populated_data_and_can_be_reapplied(phase33_db):
    conn = phase33_db
    make_phase32_schema(conn)
    tenant_id = conn.execute("INSERT INTO tenants DEFAULT VALUES RETURNING id").fetchone()["id"]
    ticket_id = conn.execute(
        """INSERT INTO tickets (
               tenant_id, body, status, source, external_id, thread_id, subject,
               safety_source_scope, safety_conversation
           ) VALUES (%s, 'My order is late', 'resolved', 'gmail', 'm1', 'checkpoint',
                     'Order', 'mailbox', 'unique')
           RETURNING id""",
        (tenant_id,),
    ).fetchone()["id"]
    conn.execute(
        """INSERT INTO tickets (tenant_id, status, body, safety_source_scope, safety_conversation)
           VALUES (%s, 'open', 'first', 'mailbox', 'ambiguous'),
                  (%s, 'open', 'second', 'mailbox', 'ambiguous')""",
        (tenant_id, tenant_id),
    )
    conn.execute("INSERT INTO ticket_issues (ticket_id) VALUES (%s)", (ticket_id,))
    conn.execute("INSERT INTO proposals (ticket_id) VALUES (%s)", (ticket_id,))
    conn.execute(
        """INSERT INTO issue_decisions (ticket_id, tenant_id, issue_id, decision, decided_by)
           VALUES (%s, %s, '0', 'approved', 'reviewer')""",
        (ticket_id, tenant_id),
    )
    conn.execute(
        """INSERT INTO outbound_log (ticket_id, source, message_id)
           VALUES (%s, 'gmail', 'm2')""",
        (ticket_id,),
    )
    conn.execute(
        """INSERT INTO ticket_send_claims (ticket_id, tenant_id, status, final_message)
           VALUES (%s, %s, 'sent', 'Here is the update')""",
        (ticket_id, tenant_id),
    )
    migration = (MIGRATIONS / "021_phase33_conversations.sql").read_text(encoding="utf8")
    for _ in range(2):
        conn.execute(migration, prepare=False)

    turn = conn.execute(
        "SELECT * FROM conversation_turns WHERE ticket_id = %s", (ticket_id,)
    ).fetchone()
    assert turn["checkpoint_thread_id"] == "checkpoint"
    assert turn["status"] == "resolved"
    assert conn.execute(
        "SELECT id FROM tickets WHERE conversation_current"
    ).fetchall() == [{"id": ticket_id}]
    for table in ("ticket_issues", "proposals", "issue_decisions"):
        row = conn.execute(sql.SQL("SELECT turn_id FROM {}").format(sql.Identifier(table))).fetchone()
        assert row["turn_id"] == turn["id"]
    rows = conn.execute(
        """SELECT direction, sender_role, sender, subject, body, provider_message_id, provider_timestamp
           FROM conversation_messages WHERE ticket_id = %s ORDER BY direction""",
        (ticket_id,),
    ).fetchall()
    assert rows == [
        dict(direction="inbound", sender_role="customer", sender=None, subject="Order",
             body="My order is late", provider_message_id="m1", provider_timestamp=None),
        dict(direction="outbound", sender_role="system", sender=None, subject=None,
             body="Here is the update", provider_message_id="m2", provider_timestamp=None),
    ]
