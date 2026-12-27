import ast
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest
from fastapi.testclient import TestClient

from graph.graph_builder import build_graph
from graph.graph_executor import execute_graph
from tools import db_pool
from tools.database.proposals import claim_proposal_decision
from tools.database.retrieve_chunks import retrieve_document_chunks
from tools.database.tenants import create_tenant

BACKEND_DIR = Path(__file__).resolve().parents[1]
TENANT_TABLES = (
    "tickets",
    "documents",
    "document_chunks",
    "proposals",
    "outbound_log",
    "token_usage_log",
    "inbound_events",
    "jobs",
    "dead_letter_jobs",
    "approved_qa",
)


def _unit_vec(seed: int) -> list[float]:
    vec = np.zeros(384, dtype=np.float32)
    vec[0] = 1.0
    vec[seed % 380 + 1] = 0.05
    vec = vec / np.linalg.norm(vec)
    return vec.tolist()


@pytest.mark.asyncio
async def test_three_tenant_vector_and_pipeline_isolation():
    await db_pool.init_db_pool()
    created_tenants: list[uuid.UUID] = []
    try:
        t_a = await create_tenant("Tenant Alpha", f"alpha-{uuid.uuid4().hex[:8]}")
        t_b = await create_tenant("Tenant Beta", f"beta-{uuid.uuid4().hex[:8]}")
        t_c = await create_tenant("Tenant Gamma", f"gamma-{uuid.uuid4().hex[:8]}")
        created_tenants.extend([t_a, t_b, t_c])

        shared_vec = _unit_vec(1)
        marker_by_tenant = {t_a: "SECRET_ALPHA", t_b: "SECRET_BETA", t_c: "SECRET_GAMMA"}

        for tid, marker in marker_by_tenant.items():
            doc_id = await db_pool.insert_and_return_id(
                "INSERT INTO documents (tenant_id, title, source, content_hash) VALUES (%s, %s, %s, %s) RETURNING id",
                (tid, f"Doc {marker}", f"src/{marker}", f"hash-{tid}"),
            )
            await db_pool.execute(
                "INSERT INTO document_chunks (tenant_id, document_id, chunk_text, embedding, chunk_index) VALUES (%s, %s, %s, %s, 0)",
                (tid, doc_id, f"API rate limit policy: {marker}", shared_vec),
            )

        with patch("tools.database.retrieve_chunks.get_embeddings", new=AsyncMock(return_value=shared_vec)):
            for tid, expected_marker in marker_by_tenant.items():
                chunks = await retrieve_document_chunks("API rate limit policy", tid)
                assert len(chunks) == 1
                assert expected_marker in chunks[0]["chunk_text"]
                for other_tid, forbidden_marker in marker_by_tenant.items():
                    if other_tid != tid:
                        assert all(forbidden_marker not in c["chunk_text"] for c in chunks)

            # Full pipeline run for Tenant A must never see Tenant B or C chunks
            from graph.schemas.schemas import DraftedAgentResolution, TicketIssue, TriageAgentSchema

            triage_resp = TriageAgentSchema(
                issues=[TicketIssue(category="usage", urgency="low", summary="API rate limit policy")]
            )

            async def fake_draft(runnable, prompt, **kwargs):
                assert "SECRET_BETA" not in prompt
                assert "SECRET_GAMMA" not in prompt
                return DraftedAgentResolution(
                    grounding_status="insufficient_evidence",
                    draft_text="",
                    citations=[],
                    uncovered_aspects="test",
                )

            with (
                patch("graph.nodes.triage_agent_node.rate_limited_ainvoke", new=AsyncMock(return_value=triage_resp)),
                patch("graph.nodes.draft_agent_node.rate_limited_ainvoke", side_effect=fake_draft),
                patch("graph.nodes.human_review.interrupt", return_value={"action": "reject", "reviewer": "test"}),
            ):
                graph = build_graph()
                final_state = await execute_graph(graph, "Tell me about API rate limit policy", t_a)

            a_chunks = final_state["retrieved_results"]["0"]
            assert len(a_chunks) == 1
            assert "SECRET_ALPHA" in a_chunks[0]["chunk_text"]
    finally:
        for tid in created_tenants:
            await db_pool.execute("DELETE FROM tenant_admins WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM proposals WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM ticket_issues WHERE ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)", (tid,))
            await db_pool.execute("DELETE FROM tickets WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM document_chunks WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM documents WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM customer_merges WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM customer_identifiers WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM customers WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tid,))
        await db_pool.close_db_pool()


@pytest.mark.asyncio
async def test_cross_tenant_api_and_decision_isolation():
    await db_pool.init_db_pool()
    created_tenants: list[uuid.UUID] = []
    try:
        t_a = await create_tenant("Tenant One", f"one-{uuid.uuid4().hex[:8]}")
        t_b = await create_tenant("Tenant Two", f"two-{uuid.uuid4().hex[:8]}")
        created_tenants.extend([t_a, t_b])

        ticket_a = await db_pool.insert_and_return_id(
            "INSERT INTO tickets (body, tenant_id, category, urgency) VALUES (%s, %s, %s, %s) RETURNING id",
            ("Tenant A secret ticket", t_a, "billing", "low"),
        )
        await db_pool.execute(
            "INSERT INTO proposals (tenant_id, ticket_id, issue_id, category, urgency, draft_text, citations, grounding_status) VALUES (%s, %s, '0', 'billing', 'low', 'Draft A', '[]'::jsonb, 'grounded')",
            (t_a, ticket_a),
        )

        # Cross-tenant claim_proposal_decision must return False
        assert await claim_proposal_decision(ticket_a, t_b, "approved", "attacker") is False

        import os
        from api.main import app
        from tools.database.admins import create_tenant_admin, get_admin_by_email
        from utils.auth import create_access_token

        os.environ.setdefault("DASHBOARD_AUTH_SECRET", "test-isolation-secret")
        email_b = f"iso_b_{uuid.uuid4().hex[:8]}@example.com"
        await create_tenant_admin(t_b, email_b, "pw12345678", "Iso B")
        admin_b = await get_admin_by_email(email_b)
        hdr_b = {"Authorization": f"Bearer {create_access_token(admin_b)}"}

        with (
            patch("api.main.init_db_pool", new=AsyncMock()),
            patch("api.main.close_db_pool", new=AsyncMock()),
            patch("api.main.build_graph", return_value=MagicMock()),
        ):
            with TestClient(app) as client:
                resp_list_b = client.get(f"/tickets?tenant_id={t_b}", headers=hdr_b)
                assert resp_list_b.status_code == 200
                assert all(t["id"] != str(ticket_a) for t in resp_list_b.json()["tickets"])

                resp_get_cross = client.get(f"/tickets/{ticket_a}?tenant_id={t_b}", headers=hdr_b)
                assert resp_get_cross.status_code == 404

                resp_decide_cross = client.post(
                    f"/tickets/{ticket_a}/decide",
                    json={"tenant_id": str(t_b), "action": "approve", "reviewer": "attacker"},
                    headers=hdr_b,
                )
                assert resp_decide_cross.status_code == 409

                # Passing tenant A's id with tenant B's token must return 403
                assert client.get(f"/tickets?tenant_id={t_a}", headers=hdr_b).status_code == 403
    finally:
        for tid in created_tenants:
            await db_pool.execute("DELETE FROM tenant_admins WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM proposals WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM ticket_issues WHERE ticket_id IN (SELECT id FROM tickets WHERE tenant_id = %s)", (tid,))
            await db_pool.execute("DELETE FROM tickets WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM document_chunks WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM documents WHERE tenant_id = %s", (tid,))
            await db_pool.execute("DELETE FROM tenants WHERE id = %s", (tid,))
        await db_pool.close_db_pool()


def test_all_tenant_table_queries_are_scoped():
    """
    Static SQL audit: every SQL string literal in non-test backend code that touches
    tenant-owned tables must reference tenant_id (either directly or via JOIN tickets).
    """
    # Explicitly permit only whole-database aggregate checks in operator migration scripts.
    # Runtime tenant queries and any other statement in these scripts remain audited.
    migration_counts = {
        "scripts/apply_phase33_34_migrations.py": {
            "select count(*) from tickets",
            "select count(*) from tickets where status not in ('ignored', 'ignored_spam')",
        },
        "scripts/apply_phase35_migration.py": {
            "select count(*) from tickets",
            "select count(*) from tickets where customer_id is null and identity_level = 'unverified'",
        },
    }
    unscoped: list[str] = []
    for py_file in BACKEND_DIR.rglob("*.py"):
        rel = py_file.relative_to(BACKEND_DIR)
        if ".venv" in rel.parts or "tests" in rel.parts or "migrations" in rel.parts:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                sql = node.value.lower()
                if sql.strip() in migration_counts.get(rel.as_posix(), set()):
                    continue
                if any(kw in sql for kw in ("select ", "insert into", "update ", "delete from")):
                    if "insert into outbound_log" in sql:
                        continue
                    if any(f" {tbl}" in sql or f"from {tbl}" in sql or f"into {tbl}" in sql for tbl in TENANT_TABLES):
                        if "tenant_id" not in sql:
                            unscoped.append(f"{rel.as_posix()}:{node.lineno}")
    assert unscoped == [], f"Unscoped SQL queries missing tenant_id: {unscoped}"
