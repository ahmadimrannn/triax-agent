"""Audit behavior against a disposable local PostgreSQL schema."""
import os
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
import pytest_asyncio
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from actions.hashing import idempotency_key, proposal_hash
from actions.transitions import transition
from tools import db_pool

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"

@pytest_asyncio.fixture
async def action_db(monkeypatch):
    dsn = os.getenv("PHASE42_TEST_POSTGRES_URI")
    if dsn:
        options = conninfo_to_dict(dsn)
        if (options.get("host") not in {"127.0.0.1", "localhost", "::1"} or options.get("hostaddr")
                or options.get("service") or options.get("options")):
            raise RuntimeError("Explicit action test database must be local")
    else:
        from scripts.safe_test_database import assert_current_test_database
        assert_current_test_database()
        dsn = os.environ["POSTGRES_URI"]
    schema = sql.Identifier(f"phase42_{uuid4().hex}")
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True, row_factory=dict_row) as admin:
        await admin.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            await admin.execute(sql.SQL("SET search_path TO {} , public").format(schema))
            await admin.execute("""CREATE TABLE tenants (id UUID PRIMARY KEY, status TEXT DEFAULT 'active');
                CREATE TABLE tickets (id UUID PRIMARY KEY, tenant_id UUID NOT NULL REFERENCES tenants(id), customer_id TEXT, identity_level TEXT, active_turn_id UUID, thread_id TEXT, UNIQUE (tenant_id,id));
                CREATE TABLE tenant_admins (id UUID PRIMARY KEY, tenant_id UUID REFERENCES tenants(id), role TEXT NOT NULL DEFAULT 'reviewer');
                CREATE TABLE connector_configs (id UUID PRIMARY KEY, tenant_id UUID REFERENCES tenants(id), kind TEXT NOT NULL DEFAULT 'stripe', enabled BOOLEAN NOT NULL DEFAULT TRUE);
                CREATE TABLE jobs (id UUID PRIMARY KEY DEFAULT gen_random_uuid(), tenant_id UUID NOT NULL REFERENCES tenants(id),
                    job_type TEXT NOT NULL, idempotency_key TEXT NOT NULL, payload JSONB NOT NULL, status TEXT NOT NULL,
                    max_attempts INTEGER NOT NULL, run_after TIMESTAMPTZ NOT NULL DEFAULT now(), UNIQUE (tenant_id,idempotency_key));
                CREATE TABLE conversation_turns (id UUID NOT NULL, ticket_id UUID NOT NULL REFERENCES tickets(id), revision INTEGER,
                    PRIMARY KEY (ticket_id,id));""", prepare=False)
            for name in ("029_phase42_procedures.sql", "030_procedure_runtime_output.sql", "031_phase43_action_foundation.sql",
                         "032_action_claims.sql", "033_action_controls.sql", "034_action_followup.sql",
                         "035_procedure_draft_metadata.sql", "036_action_slack_notifications.sql"):
                # Resolve exact file names from the migration number to follow the repository's names.
                matches = list(MIGRATIONS.glob(name[:3] + "_*.sql"))
                if len(matches) != 1:
                    raise RuntimeError("Expected one migration for " + name[:3])
                await admin.execute(matches[0].read_text(encoding="utf-8"), prepare=False)
            tenant, ticket, proc, version, run, action = [uuid4() for _ in range(6)]
            await admin.execute("INSERT INTO tenants (id) VALUES (%s)", (tenant,))
            await admin.execute("INSERT INTO tickets (id, tenant_id) VALUES (%s,%s)", (ticket, tenant))
            await admin.execute("""INSERT INTO procedures (id, tenant_id, name, trigger_intent, trigger_keywords, allowed_categories, created_by)
                VALUES (%s,%s,'Audit','audit',ARRAY['audit'],ARRAY['billing'],'test')""", (proc,tenant))
            await admin.execute("""INSERT INTO procedure_versions (id,tenant_id,procedure_id,trigger_intent,version_number,status,
                definition_json,definition_hash,created_by) VALUES (%s,%s,%s,'audit',1,'draft','{}','test','test')""", (version,tenant,proc))
            await admin.execute("""INSERT INTO procedure_runs (id,tenant_id,ticket_id,issue_id,procedure_version_id,status,current_step_id,thread_id,origin_thread_id)
                VALUES (%s,%s,%s,'0',%s,'waiting_approval','refund','test','test')""", (run,tenant,ticket,version))
            params = {"order_id":"1001", "payment_id":"pi_123", "amount_cents":4200, "currency":"USD"}
            digest = proposal_hash(tenant,ticket,"stripe","refund_order",params)
            await admin.execute("""INSERT INTO action_proposals (id,tenant_id,ticket_id,run_id,step_id,connector,action_type,
                params_json,params_hash,plain_text,amount_cents,currency,customer_key,idempotency_key)
                VALUES (%s,%s,%s,%s,'refund','stripe','refund_order',%s,%s,'Refund',4200,'USD','customer',%s)""",
                (action,tenant,ticket,run,Jsonb(params),digest,idempotency_key(action)))
            @asynccontextmanager
            async def connection():
                async with await psycopg.AsyncConnection.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
                    await conn.execute(sql.SQL("SET search_path TO {}, public").format(schema))
                    yield conn
            monkeypatch.setattr(db_pool, "get_db_connection", connection)
            yield admin, tenant, ticket, run, action, params, digest
        finally:
            await admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))

@pytest.mark.asyncio
async def test_transition_audit_has_bound_snapshot_and_cannot_be_updated(action_db):
    admin, tenant, ticket, run, action, params, digest = action_db
    await transition(tenant, action, "proposed", "rejected", "reviewer")
    async with admin.cursor() as cur:
        await cur.execute("SELECT ticket_id,run_id,step_id,actor,event,params_hash,params_snapshot FROM action_events WHERE action_id = %s ORDER BY id", (action,))
        events = await cur.fetchall()
        assert [event["event"] for event in events] == ["proposed", "rejected"]
        assert events[-1] == {"ticket_id":ticket, "run_id":run, "step_id":"refund", "actor":"reviewer",
                              "event":"rejected", "params_hash":digest, "params_snapshot":params}
        with pytest.raises(psycopg.errors.RaiseException):
            await cur.execute("UPDATE action_events SET actor = 'forged' WHERE action_id = %s", (action,))

@pytest.mark.asyncio
async def test_approved_claim_and_result_events_link_actor_parameters_and_outside_id(action_db, monkeypatch):
    from test_action_hash_approval import configure_approval, configure_ownership
    from actions.approval import approve_action, claim_action
    admin, tenant, ticket, run, action, params, digest = action_db
    reviewer = await configure_approval(admin,tenant,monkeypatch)
    await configure_ownership(admin,tenant,ticket,monkeypatch)
    await approve_action(tenant,action,reviewer)
    await claim_action(tenant,action,"worker")
    await transition(tenant,action,"executing","succeeded","worker",result={"verified":True},
                     outside_ids={"id":"re_123"},request_id="req_fixture")
    async with admin.cursor() as cur:
        await cur.execute("""SELECT ticket_id,run_id,step_id,actor,event,params_hash,params_snapshot,result_summary,outside_object_ids,request_id
            FROM action_events WHERE tenant_id = %s AND action_id = %s ORDER BY id""", (tenant,action))
        events = await cur.fetchall()
        assert [event["event"] for event in events] == ["proposed","approved","executing","succeeded"]
        assert all(event["ticket_id"] == ticket and event["run_id"] == run and event["step_id"] == "refund"
                   and event["params_hash"] == digest and event["params_snapshot"] == params for event in events)
        assert events[1]["actor"] == str(reviewer)
        assert events[-1]["result_summary"] == {"verified":True}
        assert events[-1]["outside_object_ids"] == {"id":"re_123"}
        assert events[-1]["request_id"] == "req_fixture"
        with pytest.raises(psycopg.errors.RaiseException):
            await cur.execute("DELETE FROM action_events WHERE tenant_id = %s AND action_id = %s", (tenant,action))
